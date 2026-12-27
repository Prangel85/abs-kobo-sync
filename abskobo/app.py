import os
import secrets
from datetime import timedelta

from flask import Flask

from . import kobo, logs, web
from .config import Config
from .db import DB
from .files import Files
from .library import Library


def _secret(folder):
    path = os.path.join(folder, "secret")
    if not os.path.exists(path):
        with open(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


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
        MAX_CONTENT_LENGTH=8 * 1024 * 1024, PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_NAME="abskobo", SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=config.public_url.startswith("https://"))
    db = DB(os.path.join(config.data_dir, "abs-kobo.db"))
    files = Files(os.path.join(config.data_dir, "cache"), config.kepubify, config.cache_mb)
    app.extensions["abskobo"] = {"config": config, "db": db, "files": files,
                                 "library": Library(config, db, files), "store": kobo.Store(config)}
    app.register_blueprint(web.bp)
    app.register_blueprint(kobo.bp)
    app.get("/health")(lambda: {"status": "ok"})
    logs.install(app)
    return app
