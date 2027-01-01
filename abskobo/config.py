"""Configuration, from environment variables only."""
import ipaddress
import os
import re
import shutil
from dataclasses import dataclass


def _flag(value, default):
    return default if value in (None, "") else str(value).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    abs_url: str
    public_url: str
    data_dir: str = "/data"
    store_proxy: bool = True
    store_url: str = "https://storeapi.kobo.com"
    covers_url: str = "https://cdn.kobo.com/book-images"
    cache_mb: int = 4096
    batch_size: int = 50
    batch_seconds: float = 20.0
    timeout: float = 30.0
    kepubify: str = "kepubify"
    port: int = 8484
    komga_url: str = ""  # empty = Komga is not used
    auth_header: str = ""  # header carrying the user name set by the auth proxy; empty = off
    privacy_contact: str = ""  # shown on the privacy page
    auth_trusted: tuple = ()  # networks it is accepted from; empty = any

    @classmethod
    def from_env(cls, env=os.environ):
        missing = [n for n in ("ABS_URL", "PUBLIC_URL") if not env.get(n)]
        if missing:
            raise SystemExit("Missing variables: " + ", ".join(missing))
        for name in ("ABS_URL", "PUBLIC_URL"):
            if not env[name].startswith(("http://", "https://")):
                raise SystemExit(name + " must start with http:// or https://")
        if env.get("KOMGA_URL") and not env["KOMGA_URL"].startswith(("http://", "https://")):
            raise SystemExit("KOMGA_URL must start with http:// or https://")
        header = (env.get("AUTH_PROXY_HEADER") or "").strip()
        if header and not re.fullmatch(r"[A-Za-z0-9-]+", header):
            raise SystemExit("AUTH_PROXY_HEADER is not a valid header name")
        try:
            trusted = tuple(ipaddress.ip_network(n.strip(), strict=False)
                            for n in (env.get("AUTH_PROXY_TRUSTED_IPS") or "").split(",") if n.strip())
        except ValueError as e:
            raise SystemExit("AUTH_PROXY_TRUSTED_IPS: %s" % e) from None
        config = cls(
            privacy_contact=(env.get("PRIVACY_CONTACT") or "").strip(),
            auth_header=header,
            auth_trusted=trusted,
            abs_url=env["ABS_URL"].rstrip("/"),
            komga_url=(env.get("KOMGA_URL") or "").rstrip("/"),
            public_url=env["PUBLIC_URL"].rstrip("/"),
            data_dir=env.get("DATA_DIR") or "/data",
            store_proxy=_flag(env.get("KOBO_STORE_PROXY"), True),
            store_url=(env.get("KOBO_STORE_URL") or "https://storeapi.kobo.com").rstrip("/"),
            cache_mb=int(env.get("CACHE_MAX_MB") or 4096),
            kepubify=env.get("KEPUBIFY") or "kepubify",
            port=int(env.get("PORT") or 8484),
        )
        if not shutil.which(config.kepubify):
            raise SystemExit("kepubify not found: " + config.kepubify)
        return config
