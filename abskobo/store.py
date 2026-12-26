"""Il passaggio verso il negozio Kobo ufficiale."""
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
        # Le intestazioni di Cloudflare e Traefik non vanno inoltrate: il negozio le rifiuterebbe.
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() not in _DROP_REQUEST and not k.lower().startswith(("cf-", "x-forwarded-"))}
        # Cloudflare aggiunge "br", che qui non si sa decomprimere: il Kobo riceverebbe dati illeggibili.
        headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"
                   and k.lower() not in {e.lower() for e in extra or {}}}
        headers["Accept-Encoding"] = "gzip"
        headers.update(extra or {})
        return {k: v for k, v in headers.items() if v is not None}

    def url(self, path):
        query = request.query_string.decode("latin-1")
        return self.config.store_url + "/" + path.lstrip("/") + ("?" + query if query else "")

    def fetch(self, path, headers=None):
        """La richiesta corrente girata al negozio. None se spento o non raggiungibile."""
        if not self.config.store_proxy:
            return None
        try:
            return requests.request(request.method, self.url(path), headers=self._headers(headers),
                                    data=request.get_data(), allow_redirects=False, timeout=(4, 20))
        except requests.RequestException as e:
            log.warning("negozio Kobo non raggiungibile: %s", type(e).__name__)
            return None

    @staticmethod
    def headers_of(response):
        return {k: v for k, v in response.headers.items() if k.lower() not in _DROP_RESPONSE}

    def forward(self, path):
        if not self.config.store_proxy:
            return None
        if request.method in ("GET", "HEAD"):
            return redirect(self.url(path), 307)
        r = self.fetch(path)
        return Response(r.content, r.status_code, self.headers_of(r)) if r is not None else None
