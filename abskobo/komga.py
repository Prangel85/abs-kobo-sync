"""Komga client. It presents books and progress in the same shape as the Audiobookshelf one.

Comics (CBZ, CBR, PDF, image-only EPUBs) have a page number as their position. EPUBs have a Readium
locator: chapter, fraction of the chapter and, when known, the Kobo span.
"""
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import quote, unquote

from . import comics
from .abs import AbsClient, AbsError, _fp, item_uuid

PREFIX = "komga:"
KINDS = {"library": "libraryId", "readlist": "readListId", "collection": "seriesId"}


def is_komga(item_id):
    return str(item_id).startswith(PREFIX)


def _ms(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return int((moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp() * 1000)
    except ValueError:
        return 0


def _bare(item_id):
    return item_id.removeprefix(PREFIX)


def book_from_komga(dto, series):
    """The data the Kobo needs. `series` is the one it belongs to, possibly empty."""
    media, meta, about = dto["media"], dto["metadata"], series.get("metadata") or {}
    comic = media.get("mediaProfile") != "EPUB" or bool(media.get("epubDivinaCompatible"))
    series_title = about.get("title") or dto.get("seriesTitle") or ""
    title = meta.get("title") or dto["name"]
    if series_title and not dto.get("oneshot") and series_title.casefold() not in title.casefold() and comic:
        title = "%s - %s" % (series_title, title)  # "Volume 1" alone says little on the reader
    roles = meta.get("authors") or []
    names = [a["name"] for a in roles if a.get("role") == "writer"] or [a["name"] for a in roles]
    book = {
        "id": PREFIX + dto["id"], "uuid": item_uuid(PREFIX + dto["id"]), "library": dto["libraryId"],
        "title": title, "authors": list(dict.fromkeys(names)),
        "series": None if dto.get("oneshot") else series_title or None, "sequence": meta.get("number"),
        "description": meta.get("summary") or about.get("summary") or "", "publisher": about.get("publisher") or "",
        "published": meta.get("releaseDate") or "", "language": (about.get("language") or "").strip().lower(),
        "size": dto["sizeBytes"], "is_kepub": bool(media.get("epubIsKepub")), "has_audio": False,
        "added": _ms(dto["created"]), "updated": _ms(dto["lastModified"]),
        "comic": comic, "pages": media["pagesCount"],
        "rtl": about.get("readingDirection") == "RIGHT_TO_LEFT",
    }
    book["file_fp"] = _fp(book["size"], dto["fileLastModified"], comic and [comics.VERSION, book["rtl"]])
    book["meta_fp"] = _fp(*(book[k] for k in ("title", "authors", "series", "sequence", "description", "publisher")))
    return book


def progress_from_komga(dto):
    """Komga's progress as Audiobookshelf would describe it, or None for an unread book."""
    mine = dto.get("readProgress")
    if not mine:
        return None
    media = dto["media"]
    comic = media.get("mediaProfile") != "EPUB" or media.get("epubDivinaCompatible")
    return {
        "libraryItemId": PREFIX + dto["id"], "isFinished": mine["completed"],
        "ebookLocation": "page:%d" % mine["page"] if comic else "read:" + mine["readDate"],
        "ebookProgress": 1 if mine["completed"] else mine["page"] / max(1, media["pagesCount"]),
        "lastUpdate": _ms(mine["readDate"]),
    }


class KomgaClient(AbsClient):
    service = "Komga"

    def authorise(self, session):
        session.headers["X-API-Key"] = self.token

    def me(self):
        return self.json("GET", "/api/v2/users/me")

    def _all(self, method, path, **kw):
        return self.json(method, path, params={"unpaged": "true"}, **kw).get("content") or []

    # -- what can be chosen ---------------------------------------------------------
    def containers(self):
        """Libraries, collections and read lists, as {id: {name, kind, count, members}}."""
        found = {}
        for x in self.json("GET", "/api/v1/libraries"):
            found["library:" + x["id"]] = {"kind": "library", "name": x["name"], "count": None, "members": None}
        for x in self._all("GET", "/api/v1/collections"):
            found["collection:" + x["id"]] = {"kind": "collection", "name": x["name"], "count": len(x["seriesIds"]),
                                              "members": x["seriesIds"]}
        for x in self._all("GET", "/api/v1/readlists"):
            found["readlist:" + x["id"]] = {"kind": "readlist", "name": x["name"], "count": len(x["bookIds"]),
                                            "members": x["bookIds"]}
        return found

    def books(self, chosen):
        """The books in the {id: container} given, as Komga describes them."""
        either = []
        for key, box in chosen.items():
            values = box["members"] if box["kind"] == "collection" else [key.split(":", 1)[1]]
            either += [{KINDS[box["kind"]]: {"operator": "is", "value": v}} for v in values]
        found = {}
        for i in range(0, len(either), 200):  # a huge collection must not become a huge query
            for dto in self._all("POST", "/api/v1/books/list", json={"condition": {"anyOf": either[i:i + 200]}}):
                found[dto["id"]] = dto
        return list(found.values())

    def series(self):
        return {s["id"]: s for s in self._all("GET", "/api/v1/series")}

    # -- one book --------------------------------------------------------------------
    def progress(self, item_id):
        try:
            return progress_from_komga(self.json("GET", "/api/v1/books/" + _bare(item_id)))
        except AbsError as e:
            if e.status == 404:
                return None
            raise

    def ebook(self, item_id):
        return self.call("GET", "/api/v1/books/%s/file" % _bare(item_id), stream=True)

    def pages(self, item_id):
        return self.json("GET", "/api/v1/books/%s/pages" % _bare(item_id))

    def page(self, item_id, number, as_jpeg=False):
        return self.call("GET", "/api/v1/books/%s/pages/%d" % (_bare(item_id), number),
                         params={"convert": "jpeg"} if as_jpeg else None, headers={"Accept": "image/*"}).content

    def cover(self, book, width):
        if not book["comic"]:
            return self.call("GET", "/api/v1/books/%s/thumbnail" % _bare(book["id"]))
        # Komga's thumbnails are 300 pixels: too small for a cover, so the first page is used.
        raw = comics.shrink(self.page(book["id"], 1, as_jpeg=True), width, width * 2)
        return SimpleNamespace(content=raw, headers={"Content-Type": "image/jpeg"})

    # -- writing progress -------------------------------------------------------------
    def _mark(self, item_id, method, **kw):
        self.call(method, "/api/v1/books/%s/read-progress" % _bare(item_id), **kw)

    def finish(self, item_id):
        self._mark(item_id, "PATCH", json={"completed": True})

    def unread(self, item_id):
        self._mark(item_id, "DELETE")

    def turn_to(self, item_id, page):
        self._mark(item_id, "PATCH", json={"page": page})

    def place(self, item_id):
        """(chapter, fraction of the chapter, span, fraction of the book) saved for an EPUB, or None."""
        r = self.call("GET", "/api/v1/books/%s/progression" % _bare(item_id))
        locator = (r.json() if r.status_code == 200 and r.content else {}).get("locator") or {}
        if not locator.get("href"):
            return None
        where = locator.get("locations") or {}
        return locator["href"], where.get("progression") or 0, locator.get("koboSpan"), where.get("totalProgression")

    def save_place(self, item_id, href=None, within=0.0, span=None, fraction=0.0):
        """Saves the position in an EPUB. -> fraction of the book according to Komga.

        Komga refuses positions it does not know: the nearest one before is sent, and the span
        keeps the exact point. Without a chapter, the fraction of the book is used.
        """
        known = self.json("GET", "/api/v1/books/%s/positions" % _bare(item_id)).get("positions") or []
        here = [p for p in known if unquote(p["href"]) == href or p["href"] == href]
        if here:
            before = [p for p in here if p["locations"]["progression"] <= within + 1e-6]
            at = (before or here[:1])[-1]
        elif known:
            before = [p for p in known if p["locations"]["totalProgression"] <= fraction + 1e-6]
            at, span = (before or known[:1])[-1], None
        else:
            raise ValueError("Komga has no positions for this book: it needs to be analysed again")
        locator = dict(at, koboSpan=span or at.get("koboSpan"))
        if re.search("[%+]", locator["href"]):  # Komga decodes it once more
            locator["href"] = quote(locator["href"])
        self.call("PUT", "/api/v1/books/%s/progression" % _bare(item_id), json={
            "modified": datetime.now(timezone.utc).isoformat(), "device": {"id": "abs-kobo", "name": "Kobo"},
            "locator": locator})
        return at["locations"]["totalProgression"]
