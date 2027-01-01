"""Komga next to Audiobookshelf, against both real servers. See the variables below.

KOMGA_TEST_URL and KOMGA_TEST_KEY point at a Komga whose libraries come from tests/start_komga.sh.
"""
import io
import os
import time
import zipfile

import pytest
import requests

pytestmark = pytest.mark.skipif(not (os.environ.get("KOMGA_TEST_URL") and os.environ.get("ABS_TEST_URL")),
                                reason="needs a Komga and an Audiobookshelf")
URL, KEY = os.environ.get("KOMGA_TEST_URL", ""), os.environ.get("KOMGA_TEST_KEY", "")

from test_e2e import Kobo, login, world  # noqa: E402,F401


def call(method, path, **kw):
    r = requests.request(method, URL + "/api/v1" + path, headers={"X-API-Key": KEY}, **kw)
    assert r.ok, (path, r.status_code, r.text[:300])
    return r.json() if r.content else None


def progress(book):
    return call("GET", "/books/" + book)["readProgress"]


@pytest.fixture(scope="module")
def komga(world):  # noqa: F811
    for kind in ("readlists", "collections"):
        for x in call("GET", "/%s?unpaged=true" % kind)["content"]:
            call("DELETE", "/%s/%s" % (kind, x["id"]))
    books = {b["name"]: b for b in call("POST", "/books/list?unpaged=true", json={})["content"]}
    assert all(b["media"]["status"] == "READY" for b in books.values())
    for b in books.values():
        call("DELETE", "/books/%s/read-progress" % b["id"])
    series = books["Volume 1"]["seriesId"]
    call("PATCH", "/series/%s/metadata" % series, json={"readingDirection": "RIGHT_TO_LEFT"})
    world.books = {n: b["id"] for n, b in books.items()}
    world.mixed = call("POST", "/readlists", json={"name": "Misto", "summary": "", "ordered": True, "bookIds": [
        world.books[n] for n in ("Mista 1", "Mista 2", "Mista 3")]})["id"]
    world.manga = call("POST", "/collections", json={"name": "Manga", "ordered": False, "seriesIds": [series]})["id"]
    world.config.komga_url = URL
    s = world.web = requests.Session()
    login(s, world.config.public_url, world.key)

    def post(path, **form):
        csrf = s.get(world.config.public_url + "/").text.split('name="csrf" value="')[1].split('"')[0]
        return s.post(world.config.public_url + path, data={"csrf": csrf, **form}).text
    world.post = post
    assert "does not accept this key" in post("/komga", key="wrong")
    assert "Komga connected" in post("/komga", key=KEY)
    world.kobo, world.kobo_id = world.pair("Mista", scope="some", collection=world.shelf["id"],
                                           komga=["readlist:" + world.mixed, "collection:" + world.manga])
    world.kobo.sync()
    return world


def titles(kobo):
    return sorted(m["Title"] for m in kobo.books.values())


COMICS = ["Mista 1", "Mista 3", "Serie Uno - Volume 1", "Serie Uno - Volume 2", "Serie Uno - Volume 3"]


def test_everything_arrives_with_its_shelves(komga):
    k = komga.kobo
    assert [t for t in titles(k) if not t.startswith("Libro")] == ["Acquistato", "Mista 1", "Mista 2", *COMICS[1:]]
    assert sum(t.startswith("Libro") for t in titles(k)) == 4
    shelves = {t["Name"]: len(t["Items"]) for t in k.tags.values()}
    assert shelves == {"Kobo": 4, "Misto": 3, "Manga": 3}
    assert k.sync() == ["NewEntitlement"]  # only the store's own book


@pytest.mark.parametrize("title,pages", list(zip(COMICS, (6, 8, 12, 12, 12))))
def test_comics_become_one_chapter_per_page(komga, title, pages):
    from PIL import Image
    from abskobo.position import Epub
    meta = komga.kobo.books[komga.kobo.by_title(title)]
    assert meta["DownloadUrls"][0]["Format"] == "EPUB3FL"
    raw = io.BytesIO(requests.get(meta["DownloadUrls"][0]["Url"]).content)
    with Epub(raw) as e:
        assert len(e.spine) == pages and e.spine[0]["path"] == "pages/0001.xhtml"
    with zipfile.ZipFile(raw) as z:
        assert z.testzip() is None and z.namelist()[0] == "mimetype"
        assert ('direction="rtl"' in z.read("content.opf").decode()) == title.startswith("Serie")
        for n in range(1, pages + 1):
            image = Image.open(io.BytesIO(z.read("images/%04d.jpg" % n)))
            assert image.format == "JPEG" and image.height <= 1680
            assert (image.width > image.height) == (n == 4 and title != "Mista 3")


def test_epub_from_komga_is_converted(komga):
    meta = komga.kobo.books[komga.kobo.by_title("Mista 2")]["DownloadUrls"][0]
    assert meta["Format"] == "KEPUB"
    with zipfile.ZipFile(io.BytesIO(requests.get(meta["Url"]).content)) as z:
        assert b'id="kobo.1.1"' in z.read("OEBPS/Text/due.xhtml")


def test_covers(komga):
    from PIL import Image
    uuid, cover = komga.kobo.by_title("Mista 2"), io.BytesIO()
    assert komga.kobo.get("/%s/355/530/80/False/image.jpg" % uuid).status_code == 404  # this EPUB has none
    Image.new("RGB", (300, 400)).save(cover, "JPEG")
    call("POST", "/books/%s/thumbnails?selected=true" % komga.books["Mista 2"],
         files={"file": ("c.jpg", cover.getvalue(), "image/jpeg")})
    for title in ("Mista 1", "Mista 2", "Mista 3"):
        r = komga.kobo.get("/%s/355/530/80/False/image.jpg" % komga.kobo.by_title(title))
        assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).format == "JPEG"


@pytest.mark.parametrize("title,name", [("Serie Uno - Volume 1", "Volume 1"), ("Mista 3", "Mista 3")])
def test_comic_progress_both_ways(komga, title, name):
    k, book = komga.kobo, komga.books[name]
    uuid = k.by_title(title)
    k.read(uuid, "Reading", 40, span=" ", source="pages/0005.xhtml", chapter=0)
    assert (progress(book)["page"], progress(book)["completed"]) == (5, False)
    assert "ChangedReadingState" not in k.sync()
    time.sleep(1.1)
    call("PATCH", "/books/%s/read-progress" % book, json={"page": 7})
    assert "ChangedReadingState" in k.sync()
    mark = k.states[uuid]["CurrentBookmark"]
    assert mark["Location"]["Source"] == "pages/0007.xhtml" and k.states[uuid]["StatusInfo"]["Status"] == "Reading"
    k.read(uuid, "Finished", 100, span=" ", source="pages/0001.xhtml")
    assert progress(book)["completed"]
    call("DELETE", "/books/%s/read-progress" % book)
    k.sync()
    assert k.states[uuid]["StatusInfo"]["Status"] == "ReadyToRead"


def test_epub_progress_both_ways(komga):
    k, book = komga.kobo, komga.books["Mista 2"]
    uuid = k.by_title("Mista 2")
    # Near the end of a chapter: past the last position Komga knows there.
    for span, chapter in (("kobo.12.2", 30), ("kobo.40.2", 99), ("kobo.1.1", 0)):
        k.read(uuid, "Reading", 50, span=span, chapter=chapter)
        locator = call("GET", "/books/%s/progression" % book)["locator"]
        assert locator["href"] == "OEBPS/Text/due.xhtml" and locator["koboSpan"] == span
        assert "ChangedReadingState" not in k.sync()
    time.sleep(1.1)
    positions = call("GET", "/books/%s/positions" % book)["positions"]
    there = [p for p in positions if p["href"].endswith("tre.xhtml")][2]
    there.pop("koboSpan")
    call("PUT", "/books/%s/progression" % book, json={
        "modified": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "device": {"id": "x", "name": "x"},
        "locator": there})
    k.sync()
    mark = k.states[uuid]["CurrentBookmark"]
    assert mark["Location"]["Source"] == "OEBPS/Text/tre.xhtml" and mark["Location"]["Value"] != "kobo.1.1"
    assert abs(mark["ContentSourceProgressPercent"] - 100 * there["locations"]["progression"]) <= 1


def test_komga_down_removes_nothing_and_loses_nothing(komga):
    k, before = komga.kobo, titles(komga.kobo)
    uuid = k.by_title("Serie Uno - Volume 2")
    komga.config.komga_url = "http://127.0.0.1:9"
    k.read(uuid, "Reading", 25, span=" ", source="pages/0003.xhtml")
    k.sync()
    assert titles(k) == before and len(k.tags) == 3
    page = komga.web.get(komga.config.public_url + "/").text
    assert "Komga is not responding" in page and "Not available right now" in page
    komga.config.komga_url = URL
    k.sync()
    assert progress(komga.books["Volume 2"])["page"] == 3


def test_refused_key_removes_nothing_and_loses_nothing(komga):
    """Komga may answer 401 for a while, then accept the same key again."""
    k, before = komga.kobo, titles(komga.kobo)
    komga.db.run("UPDATE komga SET key='wrong'")
    k.read(k.by_title("Serie Uno - Volume 2"), "Reading", 50, span=" ", source="pages/0004.xhtml")
    k.sync()
    assert titles(k) == before and len(k.tags) == 3
    assert "Komga refused your key. Try again" in komga.web.get(komga.config.public_url + "/").text
    komga.db.run("UPDATE komga SET key=?", KEY)
    k.sync()
    assert titles(k) == before and progress(komga.books["Volume 2"])["page"] == 4


def test_deleted_list_removes_nothing_but_unticking_does(komga):
    k, before = komga.kobo, titles(komga.kobo)
    call("DELETE", "/readlists/" + komga.mixed)
    k.sync()
    assert titles(k) == before
    library = next(x["id"] for x in call("GET", "/libraries") if x["name"] == "Misti")
    assert "Saved" in komga.post("/devices/%d" % komga.kobo_id, scope="some", shelves="on", komga="library:" + library)
    k.sync()
    assert titles(k) == ["Acquistato", "Mista 1", "Mista 2", "Mista 3", "Romanzo"]  # Komga alone works too
    assert [t["Name"] for t in k.tags.values()] == ["Misti"]


def test_going_back_to_a_version_without_komga(komga):
    """An older version ignores the new column and takes the Komga books off the reader."""
    komga.db.run("UPDATE devices SET komga=NULL WHERE id=?", komga.kobo_id)
    komga.kobo.sync()
    assert titles(komga.kobo) == ["Acquistato"]


def test_damaged_page_is_left_blank():
    from abskobo import comics

    class Client:
        def pages(self, _):
            return [{"mediaType": "image/jpeg"}] * 2

        def page(self, _, number, as_jpeg):
            return b"junk" if number == 2 else comics._jpeg(comics.Image.new("RGB", (300, 400)))
    book = {"id": "komga:x", "uuid": "u", "title": "A & <b>", "authors": ["C & D"], "language": "", "rtl": False}
    out = io.BytesIO()
    comics.build(Client(), book, out)
    from abskobo.position import Epub
    with Epub(out) as e:
        assert len(e.spine) == 2


def test_disconnect(komga):
    assert "Komga disconnected" in komga.post("/komga/disconnect")
    assert not komga.db.one("SELECT * FROM komga")
