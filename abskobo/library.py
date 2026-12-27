"""What a user has in Audiobookshelf, and how progress moves between the two sides."""
import json
import threading
import time
from datetime import datetime, timezone

from . import position
from .abs import AbsClient, AbsError, book_from_item, ms_to_kobo, progress_sig
from .logs import log

SKEW_MS = 5000


def now_ms():
    return int(time.time() * 1000)


def parse_kobo_time(value):
    try:
        text = str(value).replace("Z", "+00:00")
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return int(moment.timestamp() * 1000)
    except ValueError:
        return None


class Library:
    def __init__(self, config, db, files):
        self.config, self.db, self.files = config, db, files
        self._cache, self._locks, self._guard = {}, {}, threading.Lock()
        self._body_steps = {}

    def client(self, user):
        return AbsClient(self.config.abs_url, user["token"], self.config.timeout)

    def _lock(self, *key):
        with self._guard:
            return self._locks.setdefault(key, threading.RLock())

    # -- listing ------------------------------------------------------------------
    def snapshot(self, user, max_age=0):
        """{books, missing, collections}. `missing`: listed in ABS but with an unreachable file."""
        with self._lock("list", user["id"]):
            at, snap = self._cache.get(user["id"], (0, None))
            if snap and time.monotonic() - at < max_age:
                return snap
            client = self.client(user)
            listed = client.items()
            usable = [i for i in listed if not i.get("isMissing") and not i.get("isInvalid")
                      and str((i.get("media") or {}).get("ebookFormat") or "").lower() in ("epub", "kepub")]
            known = {r["item_id"]: r for r in self.db.all("SELECT item_id,stamp,data FROM items")}
            stale = [i["id"] for i in usable
                     if known.get(i["id"], {}).get("stamp") != str(i.get("updatedAt"))]
            fresh = {}
            if stale:
                for item in client.details(stale):
                    book = book_from_item(item)
                    if book:
                        fresh[book["id"]] = book
                with self.db.tx():
                    for b in fresh.values():
                        self.db.run("INSERT OR REPLACE INTO items VALUES(?,?,?,?)",
                                    b["id"], b["uuid"], str(b["updated"]), json.dumps(b))
            stale = set(stale)
            books = {}
            for i in usable:
                if i["id"] in stale:
                    if i["id"] in fresh:
                        books[i["id"]] = fresh[i["id"]]
                else:
                    books[i["id"]] = json.loads(known[i["id"]]["data"])
            snap = {
                "books": books,
                "missing": {i["id"] for i in listed if i.get("isMissing") or i.get("isInvalid")},
                "collections": [{"id": c["id"], "name": c["name"], "updated": c.get("lastUpdate") or 0,
                                 "created": c.get("createdAt") or 0,
                                 "items": [b["id"] for b in c.get("books") or []]}
                                for c in client.collections()],
            }
            self._cache[user["id"]] = (time.monotonic(), snap)
            return snap

    def book_by_uuid(self, uuid):
        row = self.db.one("SELECT data FROM items WHERE uuid=?", str(uuid).lower())
        return json.loads(row["data"]) if row else None

    def progress_map(self, user):
        found = {}
        for p in self.client(user).me().get("mediaProgress") or []:
            if p.get("libraryItemId") and not p.get("episodeId"):
                found[p["libraryItemId"]] = p
        return found

    # -- Kobo -> ABS ----------------------------------------------------------------
    def kobo_state(self, user, device, book, incoming):
        """The Kobo reports where it is. Saved right away; ABS is updated if it answers."""
        with self._lock("state", user["id"], book["id"]):
            status = (incoming.get("StatusInfo") or {}).get("Status")
            bookmark = incoming.get("CurrentBookmark") or {}
            row = self.db.dev_item(device["id"], book["id"]) or {}
            if status not in ("Reading", "Finished") and not row.get("reported"):
                return  # book just delivered and never opened: this is not a reset
            modified = parse_kobo_time(incoming.get("LastModified")) or now_ms()
            state = {"Status": status or "Reading", "CurrentBookmark": bookmark,
                     "Statistics": incoming.get("Statistics"), "first": not row.get("reported")}
            self.db.run("INSERT OR REPLACE INTO states SELECT ?,?,?,?,"
                        "(SELECT abs_sig FROM states WHERE user_id=? AND item_id=?),1,?",
                        user["id"], book["id"], json.dumps(state), min(modified, now_ms()),
                        user["id"], book["id"], device["id"])
            self.db.set_dev_item(device["id"], book["id"], reported=1)
            try:
                self._push(user, book)
            except (AbsError, OSError, ValueError) as e:
                log.warning("progress of '%s' saved, it goes to ABS at the next sync: %s", book["title"], e)

    def push_dirty(self, user):
        for row in self.db.all("SELECT s.item_id, i.data FROM states s JOIN items i USING(item_id) "
                               "WHERE s.user_id=? AND s.dirty=1", user["id"]):
            book = json.loads(row["data"])
            try:
                with self._lock("state", user["id"], book["id"]):
                    self._push(user, book)
            except (AbsError, OSError, ValueError) as e:
                if isinstance(e, AbsError) and e.status in (403, 404):
                    self.db.run("UPDATE states SET dirty=0 WHERE user_id=? AND item_id=?", user["id"], book["id"])
                    continue
                if isinstance(e, AbsError) and e.status is None:
                    raise
                log.warning("progress of '%s' not sent: %s", book["title"], e)

    def _push(self, user, book):
        row = self.db.one("SELECT * FROM states WHERE user_id=? AND item_id=?", user["id"], book["id"])
        if not row or not row["dirty"]:
            return
        client, state = self.client(user), json.loads(row["kobo"])
        device = self.db.one("SELECT * FROM devices WHERE id=?", row["device_id"]) or {}
        current = client.progress(book["id"])
        sig = progress_sig(current, book["has_audio"])
        bookmark = state["CurrentBookmark"]
        percent = bookmark.get("ProgressPercent")
        fraction = percent / 100 if isinstance(percent, (int, float)) else None

        changed_in_abs = sig and sig != row["abs_sig"]
        newer_in_abs = changed_in_abs and (current.get("lastUpdate") or 0) > row["modified"] + SKEW_MS
        # First opening on this reader: if it opens at the cover while ABS is further ahead,
        # the reader has not received the position yet. ABS must not be reset.
        blank_open = (changed_in_abs and state.get("first") and state["Status"] == "Reading"
                      and (fraction or 0) <= 0.02 and (current.get("ebookProgress") or 0) > 0.03)
        if newer_in_abs or blank_open:
            log.info("'%s': the position in ABS is more recent, sending it back to the Kobo", book["title"])
            self.db.run("DELETE FROM states WHERE user_id=? AND item_id=?", user["id"], book["id"])
            if device:
                self.db.set_dev_item(device["id"], book["id"], state_sig="")
            return

        payload = {}
        if state["Status"] == "Finished":
            payload["ebookProgress"] = 1
            if not book["has_audio"]:
                payload["isFinished"] = True
        else:
            if state["Status"] == "ReadyToRead":
                payload = {"ebookLocation": None, "ebookProgress": 0}
            else:
                place = self._to_abs(user, book, bookmark, device)
                if place:
                    payload = {"ebookLocation": place[0], "ebookProgress": place[1]}
                elif fraction is not None:
                    # Without an exact position the old one is dropped: ABS falls back to the percentage.
                    payload = {"ebookLocation": None, "ebookProgress": fraction}
            if payload and current and current.get("isFinished") and not book["has_audio"]:
                payload["isFinished"] = False
        if payload:
            client.save_progress(book["id"], payload)
            sig = progress_sig(client.progress(book["id"]), book["has_audio"])
            log.info("'%s': Kobo -> ABS %s%%", book["title"], round(100 * (payload.get("ebookProgress") or 0)))
        self.db.run("UPDATE states SET abs_sig=?, dirty=0 WHERE user_id=? AND item_id=?",
                    sig, user["id"], book["id"])
        if device:
            self.db.set_dev_item(device["id"], book["id"], state_sig=sig)

    def _body_step(self, client, library_id):
        at, step = self._body_steps.get(library_id, (-1e9, 4))
        if time.monotonic() - at > 600:
            step = client.body_step(library_id)
            self._body_steps[library_id] = (time.monotonic(), step)
        return step

    def _to_abs(self, user, book, bookmark, device):
        location = bookmark.get("Location") or {}
        if not location.get("Source"):
            return None
        client = self.client(user)
        original, kepub = self.files.get(book, client)
        body_step = self._body_step(client, book["library"])
        try:
            found = position.kobo_to_abs(original, kepub, location["Source"], location.get("Value"),
                                         bookmark.get("ContentSourceProgressPercent"), body_step)
        except Exception as e:  # a malformed EPUB must not stop the sync
            log.warning("'%s': position cannot be converted, using the percentage: %r", book["title"], e)
            return None
        if not found:
            log.warning("'%s': unrecognised Kobo position: %s", book["title"], location)
            return None
        cfi, fraction, style = found
        if device and device.get("src_style") != style:
            self.db.run("UPDATE devices SET src_style=? WHERE id=?", style, device["id"])
        return cfi, fraction

    # -- ABS -> Kobo ----------------------------------------------------------------
    def reading_state(self, user, device, book, progress):
        """The reading state in the Kobo's format."""
        sig = progress_sig(progress, book["has_audio"])
        row = self.db.one("SELECT * FROM states WHERE user_id=? AND item_id=?", user["id"], book["id"])
        stats = None
        if row and row["kobo"] and (row["dirty"] or row["abs_sig"] == sig):
            saved = json.loads(row["kobo"])
            status, bookmark, when = saved["Status"], saved["CurrentBookmark"], row["modified"]
            stats = saved.get("Statistics")
        elif not sig:
            status, bookmark, when = "ReadyToRead", {}, (progress or {}).get("lastUpdate") or book["added"]
        else:
            when, fraction = progress.get("lastUpdate") or now_ms(), progress.get("ebookProgress") or 0
            finished = progress.get("isFinished") if not book["has_audio"] else fraction >= 0.99
            status = "Finished" if finished else "Reading"
            bookmark = {"ProgressPercent": 100 if finished else round(fraction * 100)}
            if not finished:
                bookmark = self._to_kobo(user, book, progress, device) or bookmark
                # ABS reaches 100% on the last page; to the Kobo 100% means a finished book.
                bookmark["ProgressPercent"] = min(99, bookmark["ProgressPercent"])
        stamp = ms_to_kobo(when)
        bookmark = {k: v for k, v in bookmark.items() if v is not None}
        return {
            "EntitlementId": book["uuid"], "Created": ms_to_kobo(book["added"]),
            "LastModified": stamp, "PriorityTimestamp": stamp,
            "StatusInfo": {"LastModified": stamp, "Status": status,
                           "TimesStartedReading": 0 if status == "ReadyToRead" else 1},
            "Statistics": dict(stats or {}, LastModified=stamp),
            "CurrentBookmark": dict(bookmark, LastModified=stamp),
        }

    def _to_kobo(self, user, book, progress, device):
        try:
            original, kepub = self.files.get(book, self.client(user))
            return position.abs_to_kobo(original, kepub, progress.get("ebookLocation"),
                                        progress.get("ebookProgress"), device.get("src_style") or "full")
        except AbsError:
            raise
        except Exception as e:
            log.warning("'%s': ABS position cannot be converted, sending the percentage: %r", book["title"], e)
            return None
