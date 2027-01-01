"""Translates the reading position between Kobo and Audiobookshelf.

The Kobo stores "chapter + span number" of the KEPUB (kobo.12.3). Audiobookshelf stores an EPUB CFI
on the original file. kepubify adds tags but leaves the text alone, so the bridge between the two is
the number of non-blank characters from the start of the chapter: it is the same in both files.
"""
import html
import posixpath
import re
import zipfile
from bisect import bisect_right
from urllib.parse import unquote

from lxml import etree

_DOCTYPE = re.compile(rb"<!DOCTYPE[^>\[]*(\[.*?\]\s*)?>", re.S | re.I)
_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*);")
_XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
MAX_CHAPTER = 64 * 1024 * 1024


def _parse(raw):
    raw = _DOCTYPE.sub(b"", raw, count=1)
    head = re.match(rb"\s*(?:\xef\xbb\xbf)?<\?xml[^>]*encoding=[\"']([\w-]+)", raw)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        try:
            text = raw.decode(head.group(1).decode() if head else "utf-8-sig", "replace")
        except LookupError:
            text = raw.decode("utf-8", "replace")
    text = re.sub(r"^\ufeff?\s*<\?xml.*?\?>", "", text, count=1, flags=re.S)

    def entity(m):
        if m.group(1) in _XML_ENTITIES:
            return m.group(0)
        return html.escape(html.entities.html5.get(m.group(1) + ";", m.group(0)))

    parser = etree.XMLParser(recover=True, resolve_entities=False, no_network=True,
                             huge_tree=False, remove_comments=True, remove_pis=True)
    return etree.fromstring(_ENTITY.sub(entity, text).encode("utf-8"), parser)


def _local(el):
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _count(text):
    return sum(1 for c in text or "" if not c.isspace())


def _u16(text):
    return len(text.encode("utf-16-le")) // 2


def _body(root):
    for el in root.iter():
        if _local(el) == "body":
            return el
    return root


def _texts(el):
    """(parent element, CFI index of the text node, text) in reading order."""
    yield el, 1, el.text or ""
    for i, child in enumerate(el):
        yield from _texts_iter(child)
        yield el, 2 * i + 3, child.tail or ""


def _texts_iter(el):  # recursion follows the depth of the document, not its length
    return _texts(el)


def _steps(el, root):
    steps = []
    while el is not root:
        parent = el.getparent()
        steps.append(2 * (parent.index(el) + 1))
        el = parent
    return steps[::-1]


class Epub:
    def __init__(self, path, body_step=4):
        # The ABS 3 reader injects a security <head> into every chapter: in its CFIs
        # the body is /6 rather than /4. CFIs written here have to count the same way.
        self.body_step = body_step
        self.zip = zipfile.ZipFile(path)
        container = etree.fromstring(self._read("META-INF/container.xml"),
                                     etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
        self.opf = next(e.get("full-path") for e in container.iter() if _local(e) == "rootfile")
        self.root = posixpath.dirname(self.opf)
        opf = _parse(self._read(self.opf))
        manifest, self.spine = {}, []
        names = set(self.zip.namelist())
        for n, section in enumerate(opf):
            if _local(section) == "manifest":
                manifest = {i.get("id"): i.get("href") for i in section}
            elif _local(section) == "spine":
                for i, ref in enumerate(section):
                    href = manifest.get(ref.get("idref"))
                    if not href:
                        continue
                    path_ = posixpath.normpath(posixpath.join(self.root, unquote(href.split("#")[0])))
                    if path_ not in names:
                        continue
                    self.spine.append({
                        "path": path_,
                        "cfi": "/%d/%d" % (2 * (n + 1), 2 * (i + 1)),
                        "size": 0 if ref.get("linear") == "no" else self.zip.getinfo(path_).file_size,
                    })
        self._docs = {}

    def _read(self, name):
        if self.zip.getinfo(name).file_size > MAX_CHAPTER:  # a small file can expand to gigabytes
            raise ValueError("%s is too large" % name)
        return self.zip.read(name)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zip.close()

    def index_of(self, source):
        """The chapter the Kobo points at, and whether its path was full or relative to the OPF."""
        for name in (source, unquote(source or "")):
            name = (name or "").split("#")[0].lstrip("/")
            for i, s in enumerate(self.spine):
                if s["path"] == name:
                    return i, "full"
            for i, s in enumerate(self.spine):
                if posixpath.relpath(s["path"], self.root or ".") == name:
                    return i, "opf"
        return None, None

    def source(self, index, style):
        path = self.spine[index]["path"]
        return posixpath.relpath(path, self.root or ".") if style == "opf" else path

    def doc(self, index):
        if index not in self._docs:
            name = self.spine[index]["path"]
            self._docs[index] = _parse(self._read(name))
        return self._docs[index]

    def length(self, index):
        return sum(_count(t) for _, _, t in _texts(_body(self.doc(index))))

    def fraction(self, index, within):
        """Book percentage computed the way the ABS reader does: weight = chapter bytes."""
        total = sum(s["size"] for s in self.spine) or 1
        before = sum(s["size"] for s in self.spine[:index])
        return min(1.0, (before + self.spine[index]["size"] * within) / total)

    def at_fraction(self, fraction):
        total = sum(s["size"] for s in self.spine) or 1
        left = max(0.0, min(1.0, fraction)) * total
        for i, s in enumerate(self.spine):
            if s["size"] and left <= s["size"]:
                return i, left / s["size"]
            left -= s["size"]
        return len(self.spine) - 1, 1.0

    # -- CFI <-> characters -----------------------------------------------------
    def cfi_at(self, index, chars):
        root = self.doc(index)
        seen, last = 0, None
        for parent, step, text in _texts(_body(root)):
            n = _count(text)
            if n and seen + n > chars:
                skip = chars - seen
                for offset, c in enumerate(text):
                    if not c.isspace():
                        if skip == 0:
                            return self._cfi(index, _steps(parent, root) + [step], _u16(text[:offset]))
                        skip -= 1
            if n:
                last = (parent, step, text)
            seen += n
        if last:
            return self._cfi(index, _steps(last[0], root) + [last[1]], _u16(last[2]))
        return self._cfi(index, _steps(_body(root), root), None)

    def _cfi(self, index, steps, offset):
        inner = "".join("/%d" % s for s in [self.body_step] + steps[1:])
        # No [id] assertion: the ABS reader would jump to the element and lose the line.
        return "epubcfi(%s!%s%s)" % (self.spine[index]["cfi"], inner, "" if offset is None else ":%d" % offset)

    def chars_at(self, cfi):
        """(chapter, characters) for a CFI. For a range, its start is used."""
        inner = re.fullmatch(r"epubcfi\((.*)\)", cfi.strip(), re.S).group(1)
        inner = re.sub(r"\[(?:\^.|[^\]^])*\]", "", inner)
        parts = inner.split(",")
        inner = parts[0] + (parts[1] if len(parts) == 3 else "")
        package, _, local = inner.partition("!")
        itemref = int(re.findall(r"/(\d+)", package)[1])
        index = next(i for i, s in enumerate(self.spine) if s["cfi"].endswith("/%d" % itemref))
        steps = [int(s) for s in re.findall(r"/(\d+)", local)]
        offset = int((re.search(r":(\d+)", local) or [0, 0])[1])
        root = self.doc(index)
        body = _body(root)
        node, text_step = root, None
        if steps and steps[0] >= 4 and steps[0] % 2 == 0:  # /4 or /6: it is always the body
            node, steps = body, steps[1:]
        for s in steps:
            if s % 2:
                text_step = s
                break
            if s // 2 > len(node):  # past the last child: end of the element
                text_step, offset = 2 * len(node) + 1, 1 << 30
                break
            if s == 0:
                break
            node = node[s // 2 - 1]
        if body is not node and body not in node.iterancestors():
            return index, 0
        seen = 0
        for parent, step, text in _texts(body):
            if parent is node and step == (text_step or 1):
                if text_step:
                    prefix = text.encode("utf-16-le")[:offset * 2].decode("utf-16-le", "ignore")
                    seen += _count(prefix)
                return index, seen
            seen += _count(text)
        return index, seen

    # -- Kobo spans <-> characters ----------------------------------------------
    def spans(self, index):
        ids, starts, seen = [], [], 0
        for parent, step, text in _texts(_body(self.doc(index))):
            if step == 1 and (parent.get("id") or "").startswith("kobo."):
                ids.append(parent.get("id"))
                starts.append(seen)
            seen += _count(text)
        return ids, starts


def _find(o, k, source, value, percent_in_chapter):
    """-> (chapter in the original, characters, length of the chapter, path style) or None."""
    ki, style = k.index_of(source)
    if ki is None:
        return None
    oi = next((i for i, s in enumerate(o.spine) if s["path"] == k.spine[ki]["path"]), None)
    if oi is None:  # the cover page kepubify adds in front of some books
        return 0, 0, 1, style
    ids, starts = k.spans(ki)
    length = max(1, o.length(oi))
    if value in ids:
        return oi, starts[ids.index(value)], length, style
    if percent_in_chapter is not None:
        return oi, int(length * max(0, min(100, percent_in_chapter)) / 100), length, style
    return None


def kobo_to_abs(original, kepub, source, value, percent_in_chapter=None, body_step=4):
    """-> (cfi, fraction, path style). None if the position cannot be recognised."""
    with Epub(original, body_step) as o, Epub(kepub) as k:
        found = _find(o, k, source, value, percent_in_chapter)
        if not found:
            return None
        oi, chars, length, style = found
        return o.cfi_at(oi, chars), o.fraction(oi, chars / length), style


def kobo_to_chapter(original, kepub, source, value, percent_in_chapter=None):
    """-> (chapter path, fraction of the chapter, path style). None if not recognised."""
    with Epub(original) as o, Epub(kepub) as k:
        found = _find(o, k, source, value, percent_in_chapter)
        if not found:
            return None
        oi, chars, length, style = found
        return o.spine[oi]["path"], chars / length, style


def chapter_to_kobo(kepub, path, within, span=None, style="full"):
    """-> Kobo bookmark for a point given as chapter + fraction, or None. A known span wins."""
    with Epub(kepub) as k:
        ki = next((i for i, s in enumerate(k.spine) if s["path"] in (path, unquote(path))), None)
        if ki is None:
            return None
        ids, starts = k.spans(ki)
        found = {"ProgressPercent": round(k.fraction(ki, within) * 100),
                 "ContentSourceProgressPercent": round(within * 100)}
        if ids:
            if span not in ids:
                span = ids[max(0, bisect_right(starts, int(k.length(ki) * within)) - 1)]
            found["Location"] = {"Value": span, "Type": "KoboSpan", "Source": k.source(ki, style)}
        return found


def abs_to_kobo(original, kepub, cfi, fraction, style="full"):
    """-> Kobo bookmark. Without a valid CFI, the percentage is used as an approximation."""
    with Epub(original) as o, Epub(kepub) as k:
        try:
            oi, chars = o.chars_at(cfi)
        except (TypeError, AttributeError, StopIteration, IndexError, ValueError):
            oi, within = o.at_fraction(fraction or 0)
            chars = int(o.length(oi) * within)
        ki = next((i for i, s in enumerate(k.spine) if s["path"] == o.spine[oi]["path"]), None)
        if ki is None:
            return None
        ids, starts = k.spans(ki)
        within = min(1.0, chars / max(1, o.length(oi)))
        total = max(0, min(1, fraction if fraction else o.fraction(oi, within)))
        found = {"ProgressPercent": round(total * 100), "ContentSourceProgressPercent": round(within * 100)}
        if not ids:  # chapter kepubify did not convert, e.g. because of spaces in its file name
            return found
        # With several spans at the same point (images, blank lines) the last one wins: it holds the text.
        span = ids[max(0, bisect_right(starts, chars) - 1)]
        found["Location"] = {"Value": span, "Type": "KoboSpan", "Source": k.source(ki, style)}
        return found
