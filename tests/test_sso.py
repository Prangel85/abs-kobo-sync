"""Sign-in through an auth proxy, with a fake ABS that knows two keys."""
import ipaddress
import re
import shutil
import threading

import pytest
from flask import Flask, jsonify, request
from werkzeug.serving import make_server

from abskobo.app import create_app
from abskobo.config import Config

KEYS = {"Bearer chiave-anna": "anna", "Bearer chiave-bruno": "bruno"}


@pytest.fixture
def make(tmp_path):
    fake = Flask("abs")

    @fake.get("/api/me")
    def me():
        name = KEYS.get(request.headers.get("Authorization"))
        return jsonify({"id": "id-" + name, "username": name}) if name else ("", 401)

    @fake.get("/api/<kind>")
    def empty(kind):
        return {kind: []}

    server = make_server("127.0.0.1", 0, fake, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def build(**options):
        return create_app(Config(abs_url="http://127.0.0.1:%d" % server.server_port, public_url="http://k.test",
                                 data_dir=str(tmp_path), kepubify=shutil.which("true"), **options))
    yield build
    server.shutdown()


def H(name):
    return {"X-User": name} if name else {}


def home(client, name=None):
    return client.get("/", headers=H(name)).get_data(as_text=True)


def post(client, path, name=None, **form):
    csrf = re.search('name="csrf" value="([^"]+)"', home(client, name))[1]
    return client.post(path, data={"csrf": csrf, **form}, headers=H(name))


def inside(page, who):
    return "Your Kobos" in page and ">%s</span>" % who in page


def test_off_ignores_the_header(make):
    app = make()
    c = app.test_client()
    post(c, "/login", "anna.sso", token="chiave-anna")
    assert inside(home(c), "anna")
    assert "API key" in home(app.test_client(), "anna.sso")


def test_key_only_the_first_time(make):
    app = make(auth_header="X-User")
    c = app.test_client()
    assert "anna.sso" in home(c, "anna.sso") and "API key" in home(c, "anna.sso")
    post(c, "/login", "anna.sso", token="chiave-anna")
    assert inside(home(app.test_client(), "anna.sso"), "anna")  # another browser, no key
    assert "API key" in home(app.test_client(), "bruno.sso")
    assert "API key" in home(app.test_client())


def test_session_follows_the_proxy(make):
    app = make(auth_header="X-User")
    c = app.test_client()
    post(c, "/login", "anna.sso", token="chiave-anna")
    assert "API key" in home(c, "bruno.sso")  # same browser, another person
    post(c, "/login", "bruno.sso", token="chiave-bruno")
    assert inside(home(c, "bruno.sso"), "bruno") and inside(home(c, "anna.sso"), "anna")
    assert "API key" in home(c)  # signed out of the proxy


def test_key_session_is_not_linked_by_itself(make):
    app = make(auth_header="X-User")
    c = app.test_client()
    post(c, "/login", token="chiave-anna")
    assert inside(home(c), "anna")
    assert "API key" in home(c, "bruno.sso")


def test_switch_user(make):
    app = make(auth_header="X-User")
    c = app.test_client()
    post(c, "/login", "anna.sso", token="chiave-anna")
    post(c, "/logout", "anna.sso")
    assert "API key" in home(app.test_client(), "anna.sso")


def test_untrusted_network(make):
    app = make(auth_header="X-User", auth_trusted=(ipaddress.ip_network("10.0.0.0/8"),))
    c = app.test_client()
    csrf = re.search('name="csrf" value="([^"]+)"', c.get("/", headers=H("anna.sso"),
                     environ_base={"REMOTE_ADDR": "10.1.1.1"}).get_data(as_text=True))[1]
    c.post("/login", data={"csrf": csrf, "token": "chiave-anna"}, headers=H("anna.sso"),
           environ_base={"REMOTE_ADDR": "10.1.1.1"})
    ok = app.test_client().get("/", headers=H("anna.sso"), environ_base={"REMOTE_ADDR": "10.1.1.1"})
    assert inside(ok.get_data(as_text=True), "anna")
    assert "API key" in home(app.test_client(), "anna.sso")  # from 127.0.0.1


def test_form_from_another_site(make):
    app = make(auth_header="X-User")
    c = app.test_client()
    c.post("/login", data={"token": "chiave-bruno"}, headers=H("anna.sso"))  # without csrf
    assert "API key" in home(c, "anna.sso")
    post(c, "/login", "anna.sso", token="chiave-anna")
    app.test_client().post("/devices", data={"name": "x", "scope": "all"}, headers=H("anna.sso"))
    assert not app.extensions["abskobo"]["db"].one("SELECT 1 FROM devices")


def test_configuration(monkeypatch):
    env = {"ABS_URL": "http://a", "PUBLIC_URL": "http://b", "KEPUBIFY": "true"}
    assert Config.from_env(env).auth_header == ""
    c = Config.from_env({**env, "AUTH_PROXY_HEADER": "Remote-User", "AUTH_PROXY_TRUSTED_IPS": "10.0.0.1, 172.18.0.0/16"})
    assert c.auth_header == "Remote-User" and len(c.auth_trusted) == 2
    for bad in ({"AUTH_PROXY_HEADER": "a b"}, {"AUTH_PROXY_TRUSTED_IPS": "traefik"}):
        with pytest.raises(SystemExit):
            Config.from_env({**env, **bad})


def test_add_form_is_tucked_away_after_the_first_kobo(make):
    c = make().test_client()
    post(c, "/login", token="chiave-anna")
    assert '<details class="add' not in home(c) and "Add a Kobo</h2>" in home(c)
    post(c, "/devices", scope="all", name="K")
    page = home(c)
    assert '<details class="add button quiet"><summary>Add a Kobo</summary>' in page and 'action="/devices"' in page
