"""Log leggibili con `docker logs`, senza mai scrivere la chiave di un dispositivo."""
import logging
import os
import re
import time

log = logging.getLogger("abskobo")
_KEY = re.compile(r"/kobo/[^/?\s]+")


def redact(text):
    return _KEY.sub("/kobo/<chiave>", str(text))


def configure():
    logging.basicConfig(format="%(asctime)s %(levelname)-7s %(message)s")
    log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())


def install(app):
    from flask import g, request

    @app.before_request
    def _start():
        g.started = time.monotonic()

    @app.after_request
    def _line(response):
        if request.path != "/health":
            log.info("%s %s -> %s in %.0f ms", request.method, redact(request.path),
                     response.status_code, (time.monotonic() - g.started) * 1000)
        return response
