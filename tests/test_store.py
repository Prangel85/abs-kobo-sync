"""Pass-through to the store, no Audiobookshelf needed."""
import base64
import gzip
import json
import shutil
import threading

import pytest
from flask import Flask, Response, request
from werkzeug.serving import make_server

from abskobo.app import create_app
from abskobo.config import Config

# {"AccessToken":"a","RefreshToken":"r"} compressed with brotli
TOKENS = {"AccessToken": "a", "RefreshToken": "r"}
BROTLI = base64.b64decode("ixKAeyJBY2Nlc3NUb2tlbiI6ImEiLCJSZWZyZXNoVG9rZW4iOiJyIn0D")


@pytest.fixture
def kobo(tmp_path):
    seen, answer = [], {}
    fake = Flask("store")

    @fake.route("/<path:p>", methods=["GET", "POST"])
    def store(p):
        accepts = request.headers.get("Accept-Encoding", "")
        seen.append(accepts)
        if "body" in answer:
            return Response(answer["body"], content_type="text/html")
        if "br" in accepts:
            return Response(BROTLI, headers={"Content-Encoding": "br"}, content_type="application/json")
        if "gzip" in accepts:
            return Response(gzip.compress(json.dumps(TOKENS).encode()), headers={"Content-Encoding": "gzip"},
                            content_type="application/json")
        return Response(json.dumps(TOKENS), content_type="application/json")

    server = make_server("127.0.0.1", 0, fake, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = create_app(Config(abs_url="http://127.0.0.1:9", public_url="http://kobo.test", data_dir=str(tmp_path),
                            store_url="http://127.0.0.1:%d" % server.server_port,
                            kepubify=shutil.which("true")))
    db = app.extensions["abskobo"]["db"]
    db.run("INSERT INTO users VALUES('u','u','t')")
    db.run("INSERT INTO devices(user_id,name,key) VALUES('u','Aura','chiave')")
    yield app.test_client(), seen, answer
    server.shutdown()


def test_readable_response_behind_cloudflare(kobo):
    """Cloudflare adds `br` to Accept-Encoding: the Kobo did not ask for it and cannot read it."""
    client, seen, _ = kobo
    r = client.post("/kobo/chiave/v1/auth/refresh", json={}, headers={"Accept-Encoding": "gzip, br"})
    assert r.status_code == 200 and "Content-Encoding" not in r.headers
    assert json.loads(r.data) == TOKENS
    assert "br" not in seen[0]


def test_response_without_token_is_logged(kobo, caplog):
    client, _, answer = kobo
    answer["body"] = "<html>sfida</html>"
    with caplog.at_level("WARNING", "abskobo"):
        client.post("/kobo/chiave/v1/auth/refresh", json={})
    assert "auth/refresh" in caplog.text and "text/html" in caplog.text and "sfida" not in caplog.text


def b64(data):
    return base64.b64encode(json.dumps(data).encode()).decode()


@pytest.fixture
def strict(tmp_path):
    """A store that, like the real one, answers 400 to a token that is not its own."""
    seen, fake = [], Flask("store")

    @fake.get("/v1/library/sync")
    def sync():
        token = request.headers.get("x-kobo-synctoken")
        seen.append(token)
        if token and not token.startswith("good."):
            return Response('{"ResponseStatus":{"ErrorCode":"BadToken"}}', 400, content_type="application/json")
        return Response("[]", headers={"x-kobo-synctoken": "good.new"}, content_type="application/json")

    server = make_server("127.0.0.1", 0, fake, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = create_app(Config(abs_url="http://127.0.0.1:9", public_url="http://kobo.test", data_dir=str(tmp_path),
                            store_url="http://127.0.0.1:%d" % server.server_port, kepubify=shutil.which("true")))
    db = app.extensions["abskobo"]["db"]
    db.run("INSERT INTO users VALUES('u','u','t')")
    db.run("INSERT INTO devices(user_id,name,key) VALUES('u','Aura','chiave')")
    client = app.test_client()

    def sync_with(token):
        r = client.get("/kobo/chiave/v1/library/sync", headers={"x-kobo-synctoken": token} if token else {})
        assert r.status_code == 200
        return json.loads(base64.b64decode(r.headers["x-kobo-synctoken"]))["store"]
    yield sync_with, seen
    server.shutdown()


CWA = {"version": "1-1-0", "data": {"raw_kobo_store_token": "good.cwa", "books_last_modified": 1}}


@pytest.mark.parametrize("token,sent", [
    (None, [""]),
    ("good.x", ["good.x"]),
    (b64(CWA), ["good.cwa"]),                                                     # came from Calibre-Web
    (b64({"version": "1-2-0", "data": {"books_last_created": 1}}), [""]),       # came from kobobridge
    (b64({"app": "abskobo", "device": 1, "seq": 0, "store": None}), [""]),      # ours, never seen the store
    (b64({"app": "abskobo", "device": 1, "seq": 0, "store": b64(CWA)}), ["good.cwa"]),  # saved by 0.1.1
    ("scaduto.y", ["scaduto.y", ""]),                                           # rejected: start over
])
def test_store_only_gets_its_own_token(strict, token, sent):
    sync_with, seen = strict
    assert sync_with(token) == "good.new"
    assert seen == sent


@pytest.fixture
def firmware6(tmp_path):
    """A store that records what reaches it, and a reader that never follows redirects."""
    seen, fake = [], Flask("store")

    @fake.route("/<path:p>", methods=["GET", "POST"])
    def store(p):
        seen.append(dict(request.headers))
        if p.endswith("image.jpg"):
            return Response(b"jpeg", content_type="image/jpeg")
        return Response(json.dumps({"path": p, "query": request.query_string.decode()}), content_type="application/json",
                        headers={"x-kobo-test": "1"})

    server = make_server("127.0.0.1", 0, fake, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d" % server.server_port
    config = Config(abs_url="http://127.0.0.1:9", public_url="http://kobo.test", data_dir=str(tmp_path),
                    store_url=url, covers_url=url + "/covers", kepubify=shutil.which("true"))
    db = create_app(config).extensions["abskobo"]["db"]
    db.run("INSERT INTO users VALUES('u','u','t')")
    db.run("INSERT INTO devices(user_id,name,key) VALUES('u','K','chiave')")
    client = create_app(config).test_client()
    yield client, db, seen, server
    server.shutdown()


STORE_GETS = ["/v1/affiliate?a=1", "/v1/user/profile", "/v1/user/loyalty/benefits",
              "/v1/products/books/subscriptions", "/v1/deals", "/v1/assets"]
COVER = "/11111111-2222-3333-4444-555555555555/355/530/80/False/image.jpg"


def test_store_is_redirected_by_default(firmware6):
    client, _, seen, _ = firmware6
    assert {client.get("/kobo/chiave" + p).status_code for p in [*STORE_GETS, COVER]} == {307} and not seen


def test_firmware_6_option_never_redirects(firmware6):
    client, db, seen, server = firmware6
    db.run("UPDATE devices SET relay_store=1")
    for p in STORE_GETS:
        r = client.get("/kobo/chiave" + p, headers={"x-kobo-userkey": "k", "CF-Ray": "1", "Accept-Encoding": "br"})
        assert r.status_code == 200 and r.json["path"] == p[1:].split("?")[0] and r.headers["x-kobo-test"] == "1"
        assert seen[-1]["X-Kobo-Userkey"] == "k" and "Cf-Ray" not in seen[-1]
    assert client.get("/kobo/chiave" + STORE_GETS[0]).json["query"] == "a=1"
    r = client.get("/kobo/chiave" + COVER, headers={"x-kobo-userkey": "k"})
    assert r.data == b"jpeg" and "X-Kobo-Userkey" not in seen[-1]  # the image server gets no credentials
    server.shutdown()
    server.server_close()
    assert client.get("/kobo/chiave" + STORE_GETS[1]).status_code == 200  # store unreachable: the sync goes on


@pytest.mark.parametrize("agent,firmware", [("Mozilla/5.0 (Kobo Touch 0379/4.38.21908)", "4.38.21908"),
                                            ("eReader/0390/6.1.286258", "6.1.286258")])
def test_firmware_is_recognised(firmware6, agent, firmware):
    client, db, _, _ = firmware6
    client.get("/kobo/chiave/v1/library/sync", headers={"User-Agent": agent})
    assert db.one("SELECT firmware FROM devices")["firmware"] == firmware


def test_database_of_an_older_version(tmp_path):
    import sqlite3
    from abskobo.db import DB
    path = str(tmp_path / "a.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE devices(id INTEGER PRIMARY KEY, user_id TEXT, name TEXT)")
    con.execute("INSERT INTO devices VALUES(1,'u','K')")
    con.commit()
    con.close()
    for _ in range(2):
        assert DB(path).one("SELECT * FROM devices")["relay_store"] == 0
