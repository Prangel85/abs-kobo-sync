"""What must stay true for the page to be safe and private."""
import logging
import re
import threading
import zipfile

import pytest
from flask import Flask, redirect, request
from werkzeug.serving import make_server

from test_sso import home, inside, make, post  # noqa: F401


def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % server.server_port


@pytest.fixture
def signed_in(make):  # noqa: F811
    app = make()
    client = app.test_client()
    post(client, "/login", token="chiave-anna")
    return app, client


def test_a_copied_cookie_dies_with_sign_out(signed_in):
    app, client = signed_in
    thief = app.test_client()
    thief.set_cookie("abskobo", client.get_cookie("abskobo").value)
    assert inside(home(thief), "anna")
    post(client, "/logout")
    assert "API key" in home(thief)
    assert thief.post("/devices").status_code == 302 and not app.extensions["abskobo"]["db"].all("SELECT * FROM devices")


def test_expired_session(signed_in):
    app, client = signed_in
    app.extensions["abskobo"]["db"].run("UPDATE sessions SET expires=1")
    assert "API key" in home(client)


def test_odd_csrf_is_refused(signed_in):
    _, client = signed_in
    for csrf in ("", "-", "è", "x" * 5000):
        assert client.post("/devices", data={"csrf": csrf, "scope": "all"}).status_code == 302
    assert "had expired" in home(client)
    fresh = signed_in[0].test_client()
    assert fresh.post("/login", data={"csrf": "-", "token": "chiave-anna"}).status_code == 302
    assert "API key" in home(fresh)


def test_everything_about_a_user_can_be_deleted(signed_in):
    app, client = signed_in
    db = app.extensions["abskobo"]["db"]
    other = app.test_client()
    for c, token in ((client, "chiave-anna"), (other, "chiave-bruno")):
        post(c, "/login", token=token)
        post(c, "/devices", scope="all", name="K")
    for user in ("id-anna", "id-bruno"):
        device = db.one("SELECT id FROM devices WHERE user_id=?", user)["id"]
        db.set_dev_item(device, "book", reported=1)
        db.run("INSERT INTO dev_tags VALUES(?,'t','h')", device)
        db.run("INSERT INTO states VALUES(?,'book','{}',1,'',0,?)", user, device)
        db.run("INSERT INTO komga VALUES(?,'k')", user)
        db.run("INSERT INTO sso VALUES(?,?)", user, user)
    tables = ("users", "devices", "dev_items", "dev_tags", "states", "komga", "sso", "sessions")
    before = {n: len(db.all("SELECT * FROM " + n)) for n in tables}
    assert "has been deleted" in post(client, "/account/delete").headers.get("Location", "") + home(client)
    after = {n: len(db.all("SELECT * FROM " + n)) for n in tables}
    assert all(after[n] >= 1 for n in tables) and all(after[n] < before[n] for n in tables)
    assert not any("anna" in str(r) for n in tables for r in db.all("SELECT * FROM " + n))
    assert inside(home(other), "bruno")


def test_headers_are_everywhere(make):  # noqa: F811
    client = make(store_proxy=False).test_client()
    for path in ("/", "/privacy", "/health", "/static/logo.svg", "/favicon.ico", "/nothing", "/kobo/x/v1/library/sync"):
        r = client.get(path)
        assert r.headers["X-Content-Type-Options"] == "nosniff", path
        assert "default-src 'none'" in r.headers["Content-Security-Policy"], path
        assert "Server" not in r.headers


def test_privacy_page_is_public_and_self_contained(make):  # noqa: F811
    client = make(privacy_contact="<i>me@example.com").test_client()
    r = client.get("/privacy")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "&lt;i&gt;me@example.com" in page and "Rakuten" in page
    assert "Set-Cookie" not in r.headers
    assert not re.findall(r'(?:src|link[^>]+href)="(?:https?:)?//', page + home(client)) and "<script" not in page


def test_log_has_no_keys_nor_forged_lines(make, capfd):  # noqa: F811
    app = make(store_proxy=False)
    handler = logging.StreamHandler()
    logging.getLogger().addHandler(handler)
    try:
        from abskobo import logs
        logs.configure()
        app.test_client().get("/kobo/SECRET/v1/x%0A2027-01-01 INFO forged")
        app.logger.error("Exception on %s [GET]", "/kobo/SECRET/v1/x\r\nforged")
    finally:
        logging.getLogger().removeHandler(handler)
    out = capfd.readouterr().err
    assert "SECRET" not in out and "/kobo/<key>" in out
    assert not re.search(r"^(2027-01-01 INFO )?forged", out, re.M)


def test_identity_headers_do_not_reach_the_store(make):  # noqa: F811
    seen, store = {}, Flask("store")

    @store.post("/<path:_>")
    def anything(_):
        seen.update({k.lower(): v for k, v in request.headers.items()})
        return {}
    app = make(auth_header="X-User", store_url=serve(store))
    db = app.extensions["abskobo"]["db"]
    db.run("INSERT INTO users VALUES('u','u','t')")
    db.run("INSERT INTO devices(user_id,name,key) VALUES('u','K','k')")
    app.test_client().post("/kobo/k/v1/thing", headers={
        "X-User": "anna", "X-authentik-email": "a@b", "Remote-Email": "a@b", "X-Forwarded-For": "1.2.3.4",
        "Cookie": "a=b", "x-kobo-userkey": "mine"})
    assert seen["x-kobo-userkey"] == "mine"
    assert not {"x-user", "x-authentik-email", "remote-email", "x-forwarded-for", "cookie"} & set(seen)


def test_keys_do_not_follow_a_redirect_elsewhere():
    from abskobo.komga import KomgaClient
    seen, other, komga = [], Flask("other"), Flask("komga")

    @other.get("/<path:_>")
    def elsewhere(_):
        seen.append(request.headers.get("X-API-Key"))
        return {"id": "x"}
    target = serve(other).replace("127.0.0.1", "localhost")
    komga.get("/api/v2/users/me", endpoint="a")(lambda: redirect(target + "/there"))
    komga.get("/api/v1/libraries", endpoint="b")(lambda: redirect("/here"))

    @komga.get("/here")
    def here():
        seen.append(request.headers.get("X-API-Key"))
        return {}
    client = KomgaClient(serve(komga), "KEY")
    client.me()
    client.json("GET", "/api/v1/libraries")
    assert seen == [None, "KEY"]


def test_oversized_package_files_are_refused(tmp_path, monkeypatch):
    from abskobo import position
    monkeypatch.setattr(position, "MAX_CHAPTER", 1000)
    path = str(tmp_path / "x.epub")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml", b" " * 100000)
    with pytest.raises(ValueError, match="too large"):
        position.Epub(path)
