"""Logs meant for `docker logs`, never containing a device key."""
import logging
import os
import re
import time

log = logging.getLogger("abskobo")
_KEY = re.compile(r"/kobo/[^/?\s]+")


def redact(text):
    return _KEY.sub("/kobo/<key>", str(text))


class _Clean(logging.Filter):
    """Applies to every library: no device keys, no line breaks that could forge other log lines."""

    def filter(self, record):
        text = redact(record.getMessage())
        record.msg = "".join(c if c.isprintable() else "\\x%02x" % ord(c) for c in text)
        record.args = ()
        return True


def configure():
    logging.basicConfig(format="%(asctime)s %(levelname)-7s %(message)s")
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, _Clean) for f in handler.filters):
            handler.addFilter(_Clean())
    log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())


def install(app):
    from flask import g, request

    @app.before_request
    def _start():
        g.started = time.monotonic()

    @app.after_request
    def _line(response):
        if request.path != "/health":
            # Store redirects and covers come by the dozen on every sync: only shown with LOG_LEVEL=DEBUG.
            routine = response.status_code == 307 or (response.status_code < 400 and request.path.endswith("image.jpg"))
            log.log(logging.DEBUG if routine else logging.INFO, "%s %s -> %s in %.0f ms", request.method, redact(request.path),
                     response.status_code, (time.monotonic() - g.started) * 1000)
        return response
