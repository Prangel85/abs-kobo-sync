"""Builds the Komga test libraries: Manga (CBZ) and Misti (CBZ, CBR and EPUB). Needs the `rar` command.

python tests/comics.py FOLDER   then mount FOLDER in Komga as /books and add /books/Manga and /books/Misti
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageDraw

from epubs import make


def page(n, kind, size=(1600, 2400)):
    image = Image.new("RGB", size, (200, n * 40 % 255, 90))
    ImageDraw.Draw(image).text((200, 200), "PAGE %d" % n, fill="black", font_size=300)
    out = io.BytesIO()
    image.save(out, kind)
    return out.getvalue()


def cbz(path, pages):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for i in range(1, pages + 1):
            kind = ("JPEG", "PNG", "WEBP")[i % 3]
            z.writestr("p%03d.%s" % (i, {"JPEG": "jpg"}.get(kind, kind.lower())),
                       page(i, kind, (3200, 2400) if i == 4 else (1600, 2400)))


def cbr(path, pages):
    with tempfile.TemporaryDirectory() as folder:
        names = ["p%02d.jpg" % i for i in range(1, pages + 1)]
        for i, name in enumerate(names, 1):
            with open(os.path.join(folder, name), "wb") as f:
                f.write(page(i, "JPEG"))
        subprocess.run(["rar", "a", "-idq", "x.cbr", *names], cwd=folder, check=True)
        shutil.copy(os.path.join(folder, "x.cbr"), path)


if __name__ == "__main__":
    root = sys.argv[1]
    for volume in (1, 2, 3):
        cbz(root + "/Manga/Serie Uno/Volume %d.cbz" % volume, 12)
    cbz(root + "/Misti/Mista/Mista 1.cbz", 6)
    make(root + "/Misti/Mista/Mista 2.epub", "Mista 2")
    cbr(root + "/Misti/Mista/Mista 3.cbr", 8)
    os.makedirs(root + "/Misti/Romanzo")
    make(root + "/Misti/Romanzo/Romanzo.epub", "Romanzo")
