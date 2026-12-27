"""Full test against a real, empty Audiobookshelf. See "Development" in the README.

ABS_TEST_URL   its address, with the user root/pw123456 already created
ABS_TEST_BOOKS host folder mounted in ABS as /books
"""
import base64
import json
import os
import threading
import time
import zipfile

import pytest
import requests
from werkzeug.serving import make_server

from epubs import make

URL, BOOKS = os.environ.get("ABS_TEST_URL"), os.environ.get("ABS_TEST_BOOKS")
pytestmark = pytest.mark.skipif(not (URL and BOOKS), reason="ABS_TEST_URL is not set")
STORE_BOOK = "11111111-2222-3333-4444-555555555555"


def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % server.server_port, server


def login(s, base, key):
    csrf = s.get(base + "/").text.split('name="csrf" value="')[1].split('"')[0]
    return s.post(base + "/login", data={"token": key, "csrf": csrf})


class Abs:
    def __init__(self):
        r = requests.post(URL + "/login", json={"username": "root", "password": "pw123456"}).json()["user"]
        self.h, self.id = {"Authorization": "Bearer " + r["accessToken"]}, r["id"]

    def __call__(self, method, path, **kw):
        r = requests.request(method, URL + path, headers=self.h, **kw)
        r.raise_for_status()
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def progress(self, item):
        r = requests.get(URL + "/api/me/progress/" + item, headers=self.h)
        return r.json() if r.ok else None


class Kobo:
    """Behaves like the reader: keeps the token, goes on for as long as it is told to."""
    def __init__(self, endpoint):
        self.at, self.token, self.books, self.tags, self.states, self.rounds = endpoint, "store.token", {}, {}, {}, 0

    def get(self, path, **kw):
        return requests.get(self.at + path, allow_redirects=False, **kw)

    def sync(self, lose_last=False):
        events = []
        while True:
            r = self.get("/v1/library/sync", headers={"x-kobo-synctoken": self.token,
                         "User-Agent": "Mozilla/5.0 (Kobo Touch 0379/4.38.21908)"})
            assert r.status_code == 200, r.text
            self.rounds += 1
            if lose_last:
                return r.json()
            self.token = r.headers["x-kobo-synctoken"]
            for e in r.json():
                (kind, body), = e.items()
                events.append(kind)
                if kind.endswith("Entitlement"):
                    i = body["BookEntitlement"]["Id"]
                    if body["BookEntitlement"]["IsRemoved"]:
                        self.books.pop(i, None)
                    else:
                        self.books[i] = body["BookMetadata"]
                    if kind == "NewEntitlement" and "ReadingState" in body:
                        self.states[i] = body["ReadingState"]
                elif kind == "ChangedReadingState":
                    self.states[body["ReadingState"]["EntitlementId"]] = body["ReadingState"]
                elif kind == "DeletedTag":
                    self.tags.pop(body["Tag"]["Id"], None)
                else:
                    self.tags[body["Tag"]["Id"]] = body["Tag"]
            if r.headers.get("x-kobo-sync") != "continue":
                return events

    def read(self, book, status, percent, span=None, source="OEBPS/Text/due.xhtml", at=None, chapter=50):
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at or time.time()))
        mark = {"LastModified": when, "ProgressPercent": percent, "ContentSourceProgressPercent": chapter}
        if span:
            mark["Location"] = {"Value": span, "Type": "KoboSpan", "Source": source}
        r = requests.put(self.at + "/v1/library/%s/state" % book, json={"ReadingStates": [{
            "EntitlementId": book, "LastModified": when, "CurrentBookmark": mark,
            "Statistics": {"LastModified": when, "SpentReadingMinutes": 3, "RemainingTimeMinutes": 9},
            "StatusInfo": {"LastModified": when, "Status": status}}]})
        assert r.json()["RequestResult"] == "Success"

    def by_title(self, title):
        return next(i for i, m in self.books.items() if m["Title"] == title)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from flask import Flask, jsonify, request
    from abskobo.app import create_app
    from abskobo.config import Config

    seen, mode = [], {"status": 200, "continue": 0}
    fake = Flask("store")

    @fake.route("/<path:p>", methods=["GET", "POST", "PUT", "DELETE"])
    def store(p):
        seen.append((request.method, p, dict(request.headers)))
        if mode["status"] != 200:
            return jsonify({"ResponseStatus": {"ErrorCode": "ExpiredToken"}}), mode["status"]
        if p == "v1/initialization":
            return jsonify({"Resources": {"image_host": "https://cdn", "store_home": "www.kobo.com"}})
        if p == "v1/library/sync":
            r = jsonify([{"NewEntitlement": {"BookEntitlement": {"Id": STORE_BOOK, "IsRemoved": False},
                                             "BookMetadata": {"Title": "Acquistato"}}}])
            r.headers["x-kobo-synctoken"] = "store.new"
            if mode["continue"]:
                mode["continue"] -= 1
                r.headers["x-kobo-sync"] = "continue"
            return r
        return jsonify({"path": p})

    store_url, _ = serve(fake)
    a = Abs()
    for n in range(6):
        folder = os.path.join(BOOKS, "Autrice Prova", "Libro %d" % n)
        os.makedirs(folder, exist_ok=True)
        make(os.path.join(folder, "Libro %d.epub" % n), "Libro %d" % n)
    for lib in a("GET", "/api/libraries")["libraries"]:
        a("DELETE", "/api/libraries/" + lib["id"])
    lib = a("POST", "/api/libraries", json={"name": "Libri", "mediaType": "book", "folders": [{"fullPath": "/books"}]})
    a("POST", "/api/libraries/%s/scan" % lib["id"])
    for _ in range(60):
        items = a("GET", "/api/libraries/%s/items?limit=0" % lib["id"])["results"]
        if len(items) == 6:
            break
        time.sleep(0.5)
    ids = {i["media"]["metadata"]["title"]: i["id"] for i in items}
    assert len(ids) == 6, ids
    shelf = a("POST", "/api/collections", json={"libraryId": lib["id"], "name": "Kobo",
                                                "books": [ids["Libro %d" % n] for n in range(4)]})
    key = a("POST", "/api/api-keys", json={"name": "kobo", "userId": a.id, "isActive": True})["apiKey"]["apiKey"]

    config = Config(abs_url=URL, public_url="http://placeholder", data_dir=str(tmp_path_factory.mktemp("data")),
                    store_url=store_url, kepubify=os.environ["KEPUBIFY"], batch_size=2)
    app = create_app(config)
    config.public_url, _ = serve(app)

    class W:
        pass
    w = W()
    w.abs, w.ids, w.shelf, w.key, w.lib, w.config, w.app = a, ids, shelf, key, lib, config, app
    w.seen, w.mode, w.db = seen, mode, app.extensions["abskobo"]["db"]

    def pair(name, **form):
        s = requests.Session()
        login(s, config.public_url, key)
        page = s.get(config.public_url + "/").text
        csrf = page.split('name="csrf" value="')[1].split('"')[0]
        s.post(config.public_url + "/devices", data={"csrf": csrf, "name": name, "shelves": "on", **form})
        row = w.db.one("SELECT * FROM devices WHERE name=?", name)
        return Kobo(config.public_url + "/kobo/" + row["key"]), row["id"]
    w.pair = pair
    w.aura, w.aura_id = pair("Aura", scope="some", collection=shelf["id"])
    return w


def test_01_sign_in(world):
    base = world.config.public_url
    assert requests.get(base + "/kobo/sbagliata/v1/library/sync").status_code == 401
    r = login(requests.Session(), base, "falsa")
    assert "does not accept this key" in r.text
    assert requests.post(base + "/devices", data={"name": "x"}).text.count("Sign in")
    assert not world.db.one("SELECT 1 FROM devices WHERE name='x'")


def test_02_initialization(world):
    r = world.aura.get("/v1/initialization", headers={"CF-Connecting-IP": "1.2.3.4", "X-Forwarded-For": "1.2.3.4"})
    res = r.json()["Resources"]
    assert res["store_home"] == "www.kobo.com" and res["library_sync"].startswith(world.aura.at)
    sent = {k.lower() for k in world.seen[-1][2]}
    assert "cf-connecting-ip" not in sent and "x-forwarded-for" not in sent


def test_03_first_sync(world):
    k = world.aura
    k.sync()
    assert {m["Title"] for m in k.books.values()} == {"Libro 0", "Libro 1", "Libro 2", "Libro 3", "Acquistato"}
    assert k.rounds == 2  # two batches of 2
    tag, = k.tags.values()
    assert tag["Name"] == "Kobo" and len(tag["Items"]) == 4
    assert k.sync() == ["NewEntitlement"]  # only the fake store's own, which repeats


def test_04_download_and_cover(world):
    k = world.aura
    book = k.books[k.by_title("Libro 0")]
    r = requests.get(book["DownloadUrls"][0]["Url"])
    path = os.path.join(world.config.data_dir, "x.epub")
    open(path, "wb").write(r.content)
    assert "koboSpan" in zipfile.ZipFile(path).read("OEBPS/Text/due.xhtml").decode()
    assert "private" in r.headers["Cache-Control"] and int(r.headers["Content-Length"]) == len(r.content)
    meta = k.get("/v1/library/%s/metadata" % book["EntitlementId"]).json()[0]
    assert meta["DownloadUrls"][0]["Size"] == len(r.content)
    assert k.get("/%s/300/400/false/image.jpg" % book["CoverImageId"]).status_code in (200, 404)
    assert "cdn.kobo.com" in k.get("/%s/300/400/false/image.jpg" % STORE_BOOK).headers["Location"]


def test_05_kobo_to_abs(world):
    k, item = world.aura, world.ids["Libro 0"]
    book = k.by_title("Libro 0")
    k.read(book, "ReadyToRead", 0)
    assert world.abs.progress(item) is None  # book never opened: ABS is left alone
    k.read(book, "Reading", 48, "kobo.12.2")
    p = world.abs.progress(item)
    assert p["ebookLocation"].startswith("epubcfi(/6/6!/6/") and 0.35 < p["ebookProgress"] < 0.6
    assert not p["isFinished"]
    assert "ChangedReadingState" not in k.sync()  # does not bounce back to the reader that sent it


def test_06_abs_to_kobo(world):
    k, item = world.aura, world.ids["Libro 0"]
    cfi = world.abs.progress(item)["ebookLocation"]
    time.sleep(1.1)
    world.abs("PATCH", "/api/me/progress/" + item, json={"ebookLocation": "epubcfi(/6/8!/4/20/1:3)", "ebookProgress": .8})
    assert "ChangedReadingState" in k.sync()
    mark = k.states[k.by_title("Libro 0")]["CurrentBookmark"]
    assert mark["ProgressPercent"] == 80 and mark["Location"]["Source"] == "OEBPS/Text/tre.xhtml"
    # The Kobo repeats the position it was given: translated back it stays in the same paragraph.
    k.read(k.by_title("Libro 0"), "Reading", 80, mark["Location"]["Value"], mark["Location"]["Source"])
    assert world.abs.progress(item)["ebookLocation"].startswith("epubcfi(/6/8!/6/20/1:")
    assert cfi != world.abs.progress(item)["ebookLocation"]


def test_07_most_recent_wins(world):
    k, item = world.aura, world.ids["Libro 1"]
    book = k.by_title("Libro 1")
    k.read(book, "Reading", 40, "kobo.5.1")
    time.sleep(1.1)
    world.abs("PATCH", "/api/me/progress/" + item, json={"ebookLocation": "epubcfi(/6/8!/4/30/1:0)", "ebookProgress": .9})
    k.read(book, "Reading", 45, "kobo.9.1", at=time.time() - 3600)  # old reading that arrived late
    assert world.abs.progress(item)["ebookProgress"] == .9
    k.sync()
    assert k.states[book]["CurrentBookmark"]["ProgressPercent"] == 90


def test_08_blank_opening_does_not_reset(world):
    k, item = world.aura, world.ids["Libro 2"]
    world.abs("PATCH", "/api/me/progress/" + item, json={"ebookLocation": "epubcfi(/6/6!/4/30/1:0)", "ebookProgress": .5})
    k.read(k.by_title("Libro 2"), "Reading", 0, "kobo.1.1", "OEBPS/Text/uno.xhtml", at=time.time() + 5, chapter=0)
    assert world.abs.progress(item)["ebookProgress"] == .5
    k.sync()
    assert k.states[k.by_title("Libro 2")]["CurrentBookmark"]["ProgressPercent"] == 50


def test_09_finished_and_reread(world):
    k, item = world.aura, world.ids["Libro 0"]
    book = k.by_title("Libro 0")
    k.read(book, "Finished", 100, "kobo.1.1", "OEBPS/Text/uno.xhtml")
    p = world.abs.progress(item)
    assert p["isFinished"] and p["ebookProgress"] == 1
    k.read(book, "Reading", 5, "kobo.3.1", "OEBPS/Text/uno.xhtml")
    p = world.abs.progress(item)
    assert not p["isFinished"] and p["ebookProgress"] < .3
    world.abs("PATCH", "/api/me/progress/" + item, json={"isFinished": True})
    k.sync()
    assert k.states[book]["StatusInfo"]["Status"] == "Finished"


def test_10_second_kobo(world):
    k, _ = world.pair("Nuovo", scope="all")
    k.sync()
    assert len(k.books) == 7
    first = k.states[k.by_title("Libro 1")]
    assert first["CurrentBookmark"]["ProgressPercent"] == 90
    k.read(k.by_title("Libro 3"), "Reading", 50, "kobo.7.2")
    world.aura.sync()
    mark = world.aura.states[world.aura.by_title("Libro 3")]["CurrentBookmark"]
    assert mark["Location"]["Value"] == "kobo.7.2"  # between two Kobos the position is identical


def test_11_collection(world):
    k = world.aura
    gone, added = k.by_title("Libro 3"), world.ids["Libro 4"]
    world.abs("DELETE", "/api/collections/%s/book/%s" % (world.shelf["id"], world.ids["Libro 3"]))
    world.abs("POST", "/api/collections/%s/book" % world.shelf["id"], json={"id": added})
    k.sync()
    assert gone not in k.books and k.by_title("Libro 4")
    tag, = k.tags.values()
    assert len(tag["Items"]) == 4 and gone not in str(tag)


def test_12_removed_on_the_kobo(world):
    k = world.aura
    book = k.by_title("Libro 4")
    assert requests.delete(k.at + "/v1/library/" + book).status_code == 204
    k.books.pop(book)
    k.sync()
    assert book not in k.books
    assert world.abs("GET", "/api/items/" + world.ids["Libro 4"])["id"]


def test_13_lost_response_and_reset(world):
    k = world.aura
    world.abs("POST", "/api/collections/%s/book" % world.shelf["id"], json={"id": world.ids["Libro 5"]})
    assert "Libro 5" in json.dumps(k.sync(lose_last=True))
    k.sync()
    assert k.by_title("Libro 5")
    fresh = Kobo(k.at)  # factory reset: no token of ours
    fresh.sync()
    assert {m["Title"] for m in fresh.books.values()} == {"Libro 0", "Libro 1", "Libro 2", "Libro 5", "Acquistato"}
    k.token = fresh.token


def test_14_missing_collection_does_not_empty(world):
    k, before = world.aura, None
    before = set(k.books)
    world.db.run("UPDATE devices SET collections=? WHERE id=?", json.dumps(["non-esiste"]), world.aura_id)
    k.sync()
    assert set(k.books) == before
    world.db.run("UPDATE devices SET collections=? WHERE id=?", json.dumps([world.shelf["id"]]), world.aura_id)
    k.sync()


def test_15_metadata_and_file(world):
    k, item = world.aura, world.ids["Libro 5"]
    world.abs("PATCH", "/api/items/%s/media" % item, json={"metadata": {"title": "Titolo nuovo",
              "series": [{"name": "Saga", "sequence": "2.5"}]}})
    assert "ChangedEntitlement" in k.sync()
    assert k.books[k.by_title("Titolo nuovo")]["Series"]["NumberFloat"] == 2.5


def test_16_store(world):
    k = world.aura
    world.mode["continue"] = 2
    k.rounds = 0
    k.sync()
    assert k.rounds == 3 and json.loads(base64.b64decode(k.token))["store"] == "store.new"
    world.mode["status"] = 401
    h = {"x-kobo-synctoken": k.token}
    assert k.get("/v1/library/sync", headers=h).status_code == 401  # once, to renew
    assert k.get("/v1/library/sync", headers=h).status_code == 200  # then the ABS books go through
    world.mode["status"] = 200
    r = k.get("/v1/products/x?a=1&b=2")
    assert r.status_code == 307 and r.headers["Location"].endswith("/v1/products/x?a=1&b=2")
    assert k.get("/v1/products/%s/nextread" % k.by_title("Libro 1")).json() == {}
    r = requests.put(k.at + "/v1/library/%s/state" % STORE_BOOK, json={})
    assert r.json()["path"].endswith("/state")


def test_17_abs_down(world):
    k, item = world.aura, world.ids["Libro 1"]
    good, world.config.abs_url = world.config.abs_url, "http://127.0.0.1:9"
    k.read(k.by_title("Libro 1"), "Reading", 50, "kobo.20.1", at=time.time() + 2)
    before = set(k.books)
    k.sync()
    assert set(k.books) == before
    world.config.abs_url = good
    assert world.abs.progress(item)["ebookProgress"] == .9
    time.sleep(1)
    k.sync()
    assert .4 < world.abs.progress(item)["ebookProgress"] < .6


def test_18_isolation_between_users(world):
    a = world.abs
    try:
        u = a("POST", "/api/users", json={"username": "ospite", "password": "pw", "type": "user", "isActive": True,
              "permissions": {"download": True, "accessAllLibraries": False, "accessAllTags": True,
                              "accessExplicitContent": True, "update": False, "delete": False, "upload": False},
              "librariesAccessible": []})["user"]
    except requests.HTTPError:
        u = next(x for x in a("GET", "/api/users")["users"] if x["username"] == "ospite")
    key = a("POST", "/api/api-keys", json={"name": "o", "userId": u["id"], "isActive": True})["apiKey"]["apiKey"]
    s = requests.Session()
    base = world.config.public_url
    page = login(s, base, key).text
    assert "<h2>Aura" not in page and "ospite" in page
    csrf = page.split('name="csrf" value="')[1].split('"')[0]
    s.post(base + "/devices/%d/delete" % world.aura_id, data={"csrf": csrf})
    assert world.db.one("SELECT 1 FROM devices WHERE id=?", world.aura_id)
    s.post(base + "/devices", data={"csrf": csrf, "name": "Ospite", "scope": "all"})
    k = Kobo(base + "/kobo/" + world.db.one("SELECT key FROM devices WHERE name='Ospite'")["key"])
    k.sync()
    assert set(k.books) == {STORE_BOOK}
    book = world.aura.by_title("Libro 1")
    assert k.get("/download/%s/kepub" % book).status_code == 404


def test_19_replaced_file(world):
    k, item = world.aura, world.ids["Libro 1"]
    book = k.by_title("Libro 1")
    make(os.path.join(BOOKS, "Autrice Prova", "Libro 1", "Libro 1.epub"), "Libro 1", paragraphs=60)
    world.abs("POST", "/api/items/%s/scan" % item)
    events = k.sync()
    assert events.index("ChangedEntitlement") < events.index("NewEntitlement") and book in k.books
    r = requests.get(k.books[book]["DownloadUrls"][0]["Url"])
    path = os.path.join(world.config.data_dir, "y.epub")
    open(path, "wb").write(r.content)
    assert "Paragrafo 59" in zipfile.ZipFile(path).read("OEBPS/Text/due.xhtml").decode()
