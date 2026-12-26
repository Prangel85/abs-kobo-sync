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
            # Rimandi allo store e copertine sono decine per sync: si vedono solo con LOG_LEVEL=DEBUG.
            routine = response.status_code == 307 or (response.status_code < 400 and request.path.endswith("image.jpg"))
            log.log(logging.DEBUG if routine else logging.INFO, "%s %s -> %s in %.0f ms", request.method, redact(request.path),
                     response.status_code, (time.monotonic() - g.started) * 1000)
        return response
