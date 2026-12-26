"""Configurazione, solo da variabili d'ambiente."""
import os
import shutil
from dataclasses import dataclass


def _flag(value, default):
    return default if value in (None, "") else str(value).strip().lower() in ("1", "true", "yes", "si", "on")


@dataclass
class Config:
    abs_url: str
    public_url: str
    data_dir: str = "/data"
    store_proxy: bool = True
    store_url: str = "https://storeapi.kobo.com"
    cache_mb: int = 4096
    batch_size: int = 50
    batch_seconds: float = 20.0
    timeout: float = 30.0
    kepubify: str = "kepubify"
    port: int = 8484

    @classmethod
    def from_env(cls, env=os.environ):
        missing = [n for n in ("ABS_URL", "PUBLIC_URL") if not env.get(n)]
        if missing:
            raise SystemExit("Variabili mancanti: " + ", ".join(missing))
        for name in ("ABS_URL", "PUBLIC_URL"):
            if not env[name].startswith(("http://", "https://")):
                raise SystemExit(name + " deve iniziare con http:// o https://")
        config = cls(
            abs_url=env["ABS_URL"].rstrip("/"),
            public_url=env["PUBLIC_URL"].rstrip("/"),
            data_dir=env.get("DATA_DIR") or "/data",
            store_proxy=_flag(env.get("KOBO_STORE_PROXY"), True),
            store_url=(env.get("KOBO_STORE_URL") or "https://storeapi.kobo.com").rstrip("/"),
            cache_mb=int(env.get("CACHE_MAX_MB") or 4096),
            kepubify=env.get("KEPUBIFY") or "kepubify",
            port=int(env.get("PORT") or 8484),
        )
        if not shutil.which(config.kepubify):
            raise SystemExit("kepubify non trovato: " + config.kepubify)
        return config
