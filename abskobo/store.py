"""Pass-through to the official Kobo store."""
import requests
from flask import Response, redirect, request

from .logs import log

_DROP_REQUEST = {"host", "connection", "content-length", "transfer-encoding", "cookie", "forwarded",
                 "x-real-ip", "true-client-ip", "cdn-loop", "te", "upgrade", "via"}
_DROP_RESPONSE = {"connection", "content-encoding", "content-length", "transfer-encoding", "keep-alive",
                  "set-cookie", "date", "server", "alt-svc"}


class Store:
    def __init__(self, config):
        self.config = config

    def _headers(self, extra=None):
        # Headers added by reverse proxies and CDNs must not be forwarded: the store would reject them.
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() not in _DROP_REQUEST and k.lower() != self.config.auth_header.lower()
                   and not k.lower().startswith(("cf-", "x-forwarded-", "x-authentik-", "remote-"))}
        # Some CDNs (Cloudflare) add "br", which cannot be decompressed here: the Kobo would get garbage.
        headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"
                   and k.lower() not in {e.lower() for e in extra or {}}}
        headers["Accept-Encoding"] = "gzip"
        headers.update(extra or {})
        return {k: v for k, v in headers.items() if v is not None}

    def url(self, path):
        query = request.query_string.decode("latin-1")
        return self.config.store_url + "/" + path.lstrip("/") + ("?" + query if query else "")

    def fetch(self, path, headers=None):
        """The current request relayed to the store. None if disabled or unreachable."""
        if not self.config.store_proxy:
            return None
        try:
            return requests.request(request.method, self.url(path), headers=self._headers(headers),
                                    data=request.get_data(), allow_redirects=False, timeout=(4, 20))
        except requests.RequestException as e:
            log.warning("Kobo store unreachable: %s", type(e).__name__)
            return None

    @staticmethod
    def headers_of(response):
        return {k: v for k, v in response.headers.items() if k.lower() not in _DROP_RESPONSE}

    def forward(self, path, relay=False):
        """Sends the reader to the store or, with `relay`, fetches the answer on its behalf.

        Firmware 6 stops syncing at the first redirect, so it needs the latter.
        """
        if not self.config.store_proxy:
            return None
        if request.method in ("GET", "HEAD") and not relay:
            return redirect(self.url(path), 307)
        r = self.fetch(path)
        return Response(r.content, r.status_code, self.headers_of(r)) if r is not None else None

    def cover(self, image_id, width, height, relay=False):
        """The cover of a store book, from the public image server."""
        url = "%s/%s/%s/%s/false/image.jpg" % (self.config.covers_url, image_id, width, height)
        if not self.config.store_proxy:
            return Response(status=404)
        if not relay:
            return redirect(url, 307)
        try:
            r = requests.get(url, timeout=(4, 20))
        except requests.RequestException:
            return Response(status=502)
        return Response(r.content, r.status_code, content_type=r.headers.get("Content-Type"))
