import os
import secrets
from datetime import timedelta

from flask import Flask, request

from . import kobo, logs, web
from .config import Config
from .db import DB
from .files import Files
from .library import Library

MAX_BODY = 8 * 1024 * 1024


def _secret(folder):
    path = os.path.join(folder, "secret")
    if not os.path.exists(path):
        with open(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


def _protect(response):
    """For every answer, including what is relayed from other servers: nothing in it may run as a page."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if request.endpoint in ("static", "favicon"):
        response.headers["Cache-Control"] = "public, max-age=86400"
    return response


def create_app(config=None):
    os.umask(0o077)  # /data holds API keys: keep them readable by this process only
    logs.configure()
    config = config or Config.from_env()
    os.makedirs(config.data_dir, exist_ok=True)
    app = Flask(__name__)
    app.secret_key = _secret(config.data_dir)
    app.json.sort_keys = False
    app.url_map.merge_slashes = True
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_BODY, PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_NAME="abskobo", SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=config.public_url.startswith("https://"))
    db = DB(os.path.join(config.data_dir, "abs-kobo.db"))
    files = Files(os.path.join(config.data_dir, "cache"), config.kepubify, config.cache_mb)
    app.extensions["abskobo"] = {"config": config, "db": db, "files": files,
                                 "library": Library(config, db, files), "store": kobo.Store(config)}
    app.register_blueprint(web.bp)
    app.register_blueprint(kobo.bp)
    app.get("/health")(lambda: {"status": "ok"})
    app.get("/favicon.ico", endpoint="favicon")(lambda: app.send_static_file("favicon.ico"))
    app.after_request(_protect)
    if config.auth_header and not config.auth_trusted:
        logs.log.warning("AUTH_PROXY_HEADER is on and accepted from any address: make sure that this port can only be "
                         "reached through the proxy, or set AUTH_PROXY_TRUSTED_IPS")
    logs.install(app)
    return app
