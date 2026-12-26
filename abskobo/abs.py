"""Client Audiobookshelf. L'unica scrittura è il progresso di lettura dell'utente."""
import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone

import requests

# Stesso spazio di nomi di kobobridge: chi arriva da lì mantiene gli stessi identificativi.
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_DNS, "kobobridge")


def item_uuid(item_id):
    return str(uuid.uuid5(NAMESPACE, str(item_id)))


class AbsError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class AbsClient:
    def __init__(self, base_url, token, timeout=30.0):
        self.base, self.token, self.timeout = base_url, token, timeout
        self._local = threading.local()

    @property
    def session(self):
        if not hasattr(self._local, "session"):
            self._local.session = requests.Session()
            self._local.session.headers["Authorization"] = "Bearer " + self.token
        return self._local.session

    def call(self, method, path, **kw):
        try:
            r = self.session.request(method, self.base + path, timeout=self.timeout, **kw)
        except requests.RequestException as e:
            raise AbsError("Audiobookshelf non raggiungibile: %s" % type(e).__name__) from e
        if r.status_code >= 400:
            r.close()
            raise AbsError("Audiobookshelf ha risposto %s a %s" % (r.status_code, path), r.status_code)
        return r

    def json(self, method, path, **kw):
        try:
            return self.call(method, path, **kw).json()
        except ValueError as e:
            raise AbsError("Risposta non valida da Audiobookshelf per " + path) from e

    def me(self):
        return self.json("GET", "/api/me")

    def body_step(self, library_id):
        """Vedi position.Epub: dipende dalla versione di ABS e da un'impostazione della libreria."""
        version = str(self.json("GET", "/status").get("serverVersion") or "")
        if not version.split(".")[0].isdigit() or int(version.split(".")[0]) < 3:
            return 4
        library = self.json("GET", "/api/libraries/" + library_id)
        library = library.get("library") or library
        return 4 if (library.get("settings") or {}).get("epubsAllowScriptedContent") else 6

    def items(self):
        found = []
        for lib in self.json("GET", "/api/libraries").get("libraries") or []:
            if lib.get("mediaType", "book") == "book":
                page = self.json("GET", "/api/libraries/%s/items" % lib["id"], params={"limit": 0, "minified": 1})
                found += page.get("results") or []
        return found

    def details(self, ids):
        found = []
        for i in range(0, len(ids), 100):
            found += self.json("POST", "/api/items/batch/get",
                               json={"libraryItemIds": ids[i:i + 100]}).get("libraryItems") or []
        return found

    def collections(self):
        return self.json("GET", "/api/collections").get("collections") or []

    def progress(self, item_id):
        try:
            return self.json("GET", "/api/me/progress/" + item_id)
        except AbsError as e:
            if e.status == 404:
                return None
            raise

    def save_progress(self, item_id, payload):
        self.call("PATCH", "/api/me/progress/" + item_id, json=payload)

    def ebook(self, item_id):
        return self.call("GET", "/api/items/%s/ebook" % item_id, stream=True)

    def cover(self, item_id, width):
        return self.call("GET", "/api/items/%s/cover" % item_id, params={"width": width, "format": "jpeg"})


def _fp(*parts):
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def book_from_item(item):
    """Riduce un elemento ABS ai soli dati che servono al Kobo. None se non ha un EPUB."""
    media = item.get("media") or {}
    ebook = media.get("ebookFile") or {}
    if str(ebook.get("ebookFormat") or "").lower() not in ("epub", "kepub"):
        return None
    meta, fmeta = media.get("metadata") or {}, ebook.get("metadata") or {}
    series = (meta.get("series") or [None])[0] or {}
    book = {
        "id": item["id"],
        "uuid": item_uuid(item["id"]),
        "library": item.get("libraryId"),
        "title": meta.get("title") or "Senza titolo",
        "authors": [a["name"] for a in meta.get("authors") or [] if a.get("name")],
        "series": series.get("name"),
        "sequence": series.get("sequence"),
        "description": meta.get("description") or "",
        "publisher": meta.get("publisher") or "",
        "published": str(meta.get("publishedDate") or meta.get("publishedYear") or ""),
        "language": (meta.get("language") or "").strip().lower(),
        "size": int(fmeta.get("size") or 0),
        "is_kepub": str(fmeta.get("filename") or "").lower().endswith((".kepub.epub", ".kepub")),
        "has_audio": bool(media.get("numTracks")),
        "added": item.get("addedAt") or 0,
        "updated": item.get("updatedAt") or 0,
    }
    book["file_fp"] = _fp(book["size"], int(fmeta.get("mtimeMs") or 0))
    book["meta_fp"] = _fp(*(book[k] for k in ("title", "authors", "series", "sequence", "description", "publisher")))
    return book


def progress_sig(progress, has_audio):
    """Impronta del solo progresso dell'ebook: ascoltare l'audiolibro non deve cambiarla."""
    if not progress:
        return ""
    location, fraction = progress.get("ebookLocation"), progress.get("ebookProgress") or 0
    finished = bool(progress.get("isFinished")) and not has_audio
    if not location and not fraction and not finished:
        return ""
    return _fp(location, round(float(fraction), 6), finished)


def ms_to_kobo(ms):
    return datetime.fromtimestamp((ms or 0) / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
