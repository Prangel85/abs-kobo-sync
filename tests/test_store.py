"""Il passaggio verso lo store, senza bisogno di Audiobookshelf."""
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

# {"AccessToken":"a","RefreshToken":"r"} compresso con brotli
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


def test_risposta_leggibile_anche_dietro_cloudflare(kobo):
    """Cloudflare aggiunge `br` ad Accept-Encoding: il Kobo non l'ha chiesto e non lo sa leggere."""
    client, seen, _ = kobo
    r = client.post("/kobo/chiave/v1/auth/refresh", json={}, headers={"Accept-Encoding": "gzip, br"})
    assert r.status_code == 200 and "Content-Encoding" not in r.headers
    assert json.loads(r.data) == TOKENS
    assert "br" not in seen[0]


def test_risposta_senza_token_si_vede_nel_log(kobo, caplog):
    client, _, answer = kobo
    answer["body"] = "<html>sfida</html>"
    with caplog.at_level("WARNING", "abskobo"):
        client.post("/kobo/chiave/v1/auth/refresh", json={})
    assert "auth/refresh" in caplog.text and "text/html" in caplog.text and "sfida" not in caplog.text


def b64(data):
    return base64.b64encode(json.dumps(data).encode()).decode()


@pytest.fixture
def strict(tmp_path):
    """Uno store che, come quello vero, risponde 400 a un token non suo."""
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
    (b64(CWA), ["good.cwa"]),                                                     # veniva da Calibre-Web
    (b64({"version": "1-2-0", "data": {"books_last_created": 1}}), [""]),       # veniva da kobobridge
    (b64({"app": "abskobo", "device": 1, "seq": 0, "store": None}), [""]),      # nostro, mai visto lo store
    (b64({"app": "abskobo", "device": 1, "seq": 0, "store": b64(CWA)}), ["good.cwa"]),  # salvato dalla 0.1.1
    ("scaduto.y", ["scaduto.y", ""]),                                           # rifiutato: riparte da capo
])
def test_allo_store_arriva_solo_il_suo_token(strict, token, sent):
    sync_with, seen = strict
    assert sync_with(token) == "good.new"
    assert seen == sent
