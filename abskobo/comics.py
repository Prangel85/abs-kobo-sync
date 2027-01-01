"""Turns the pages of a comic into a fixed-layout EPUB, one chapter per page.

One page per chapter is what makes progress work: the Kobo reports the chapter, that is the page.
"""
import html
import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from .abs import AbsError
from .logs import log

VERSION = 1  # change it when the output changes: the Kobo then downloads the comics again
WIDTH, HEIGHT = 1264, 1680  # a 7" Kobo; smaller readers scale it down, bigger files only waste space
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF")  # nothing else gets opened: fewer parsers, fewer holes
READABLE = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp", "image/tiff"}

CONTAINER = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
             '</container>')
PAGE = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><head>'
        '<title>%d</title><meta name="viewport" content="width=%d, height=%d"/>'
        '<style type="text/css">html,body{margin:0;padding:0}img{display:block;width:%dpx;height:%dpx}</style></head>'
        '<body><div><img src="../images/%04d.jpg" alt="%d" width="%d" height="%d"/></div></body></html>')
NAV = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
       'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>%s</title></head><body><nav epub:type="toc"><ol>'
       '<li><a href="pages/0001.xhtml">%s</a></li></ol></nav></body></html>')
OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id" \
prefix="rendition: http://www.idpf.org/vocab/rendition/#">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:uuid:{uuid}</dc:identifier>
<dc:title>{title}</dc:title>{authors}<dc:language>{language}</dc:language>
<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta><meta name="cover" content="i0001"/>
<meta property="rendition:layout">pre-paginated</meta><meta property="rendition:orientation">auto</meta>
<meta property="rendition:spread">none</meta></metadata>
<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
{items}</manifest>
<spine page-progression-direction="{direction}">{spine}</spine></package>"""


def source(page):
    return "pages/%04d.xhtml" % page


def page_of(location, pages):
    """The page a Kobo location points at, or None."""
    found = re.search(r"pages/(\d{4,})\.xhtml", str(location or ""))
    return int(found.group(1)) if found and 1 <= int(found.group(1)) <= pages else None


def _limits(width, height):
    if height > 3 * width:  # webtoon strip: only the width matters
        return WIDTH, height
    return (2 * WIDTH if width > height else WIDTH), HEIGHT


def _image(raw):
    image = Image.open(io.BytesIO(raw), formats=FORMATS)
    image.load()
    return image


def _jpeg(image):
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        paper = Image.new("RGB", image.size, "white")
        paper.paste(image, mask=image.getchannel("A"))
        image = paper
    elif image.mode not in ("L", "RGB"):
        image = image.convert("L" if image.mode in ("1", "I;16") else "RGB")
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def shrink(raw, width, height):
    image = _image(raw)
    image.thumbnail((width, height), Image.LANCZOS)
    return _jpeg(image)


def _prepare(raw):
    """-> (JPEG, width, height), no larger than a Kobo can show."""
    image = Image.open(io.BytesIO(raw), formats=FORMATS)
    limits = _limits(*image.size)
    if image.format == "JPEG" and image.mode in ("L", "RGB") \
            and image.width <= limits[0] and image.height <= limits[1]:
        image.load()  # a broken file must be noticed here, not on the reader
        return raw, image.width, image.height
    image.draft("RGB" if image.mode == "RGB" else None, limits)  # JPEG only: decodes at a reduced size
    image.load()
    image.thumbnail(limits, Image.LANCZOS)
    return _jpeg(image), image.width, image.height


def _page(client, book, number, kind):
    for as_jpeg in (False, True) if kind in READABLE else (True,):
        try:
            return _prepare(client.page(book["id"], number, as_jpeg))
        except AbsError as e:
            if e.status is None or e.status in (401, 403):
                raise
            problem = e
        except Exception as e:  # Pillow raises all sorts of errors on damaged images
            problem = e
    log.warning("'%s': page %d is unreadable, leaving it blank: %s", book["title"], number, problem)
    return _jpeg(Image.new("L", (WIDTH, HEIGHT), 255)), WIDTH, HEIGHT


def build(client, book, path):
    """Writes the EPUB of a comic."""
    kinds = [p.get("mediaType") for p in client.pages(book["id"])]
    if not kinds:
        raise ValueError("the comic has no pages")
    numbers = range(1, len(kinds) + 1)
    esc = html.escape
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z, ThreadPoolExecutor(4) as pool:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("nav.xhtml", NAV % (esc(book["title"]), esc(book["title"])))
        z.writestr("content.opf", OPF.format(
            uuid=book["uuid"], title=esc(book["title"]), language=esc(book["language"] or "und"),
            authors="".join("<dc:creator>%s</dc:creator>" % esc(a) for a in book["authors"]),
            direction="rtl" if book["rtl"] else "ltr",
            items="".join('<item id="p%04d" href="%s" media-type="application/xhtml+xml"/>'
                          '<item id="i%04d" href="images/%04d.jpg" media-type="image/jpeg"%s/>\n'
                          % (n, source(n), n, n, ' properties="cover-image"' if n == 1 else "") for n in numbers),
            spine="".join('<itemref idref="p%04d"/>' % n for n in numbers)))
        for start in range(0, len(kinds), 16):  # a few at a time: a whole volume may not fit in memory
            some = numbers[start:start + 16]
            for n, (raw, w, h) in zip(some, pool.map(lambda n: _page(client, book, n, kinds[n - 1]), some)):
                z.writestr("images/%04d.jpg" % n, raw, zipfile.ZIP_STORED)
                z.writestr(source(n), PAGE % (n, w, h, w, h, n, n, w, h))
