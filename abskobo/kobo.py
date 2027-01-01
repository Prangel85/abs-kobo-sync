"""The Kobo sync protocol, under /kobo/<device key>/."""
import base64
import json
import os
import re
import secrets
import threading
import time
import uuid

from flask import Blueprint, Response, current_app, g, jsonify, request, send_file

from .abs import NAMESPACE, AbsError, _fp, ms_to_kobo, progress_sig
from .komga import is_komga
from .library import now_ms
from .logs import log
from .resources import build_resources
from .store import Store

SYNC_HEADER = "x-kobo-synctoken"
CATEGORY = "00000000-0000-0000-0000-000000000001"
UUID = "[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_LANGS = {"italian": "it", "italiano": "it", "english": "en", "inglese": "en", "french": "fr", "français": "fr",
          "german": "de", "deutsch": "de", "spanish": "es", "español": "es", "ita": "it", "eng": "en",
          "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "spa": "es"}

bp = Blueprint("kobo", __name__, url_prefix="/kobo/<key>")
_sync_locks, _guard, _last_401 = {}, threading.Lock(), {}


def ext(name):
    return current_app.extensions["abskobo"][name]


@bp.url_value_preprocessor
def _key(_endpoint, values):
    g.key = (values or {}).pop("key", "")


@bp.before_request
def _authenticate():
    g.device = ext("db").one("SELECT * FROM devices WHERE key=?", g.key) if g.key else None
    if not g.device:
        return jsonify({"error": "unknown device"}), 401
    g.user = ext("db").one("SELECT * FROM users WHERE id=?", g.device["user_id"])
    return None


@bp.after_request
def _private(response):
    # Covers end in .jpg: without this a CDN would keep them in its public cache.
    response.headers["Cache-Control"] = "private, no-transform, max-age=%d" % (
        86400 if request.path.endswith("image.jpg") and response.status_code == 200 else 0)
    return response


def prefix():
    return "%s/kobo/%s" % (ext("config").public_url, g.device["key"])


def own_book(book_uuid):
    """The book, if it is one of those given to this reader. Otherwise it belongs to the store."""
    if not re.fullmatch(UUID, book_uuid or ""):
        return None
    book = ext("library").book_by_uuid(book_uuid)
    if not book:
        return None
    db, device_id = ext("db"), g.device["id"]
    pending = json.loads((db.one("SELECT pending FROM devices WHERE id=?", device_id) or {}).get("pending") or "[]")
    if any(op[0] == "put" and op[1] == book["id"] for op in pending):
        db.commit_pending(device_id)  # it asks for a book from the last response: so it did receive it
    return book if db.dev_item(device_id, book["id"]) else None


# -- book descriptions -------------------------------------------------------------
def metadata(book):
    cached = ext("files").cached(book)
    published = re.match(r"\d{4}(-\d{2}-\d{2})?", book["published"])
    date = (published.group(0) if published else ms_to_kobo(book["added"])[:10])
    language = book["language"]
    data = {
        "Categories": [CATEGORY], "Genre": CATEGORY,
        "Contributors": book["authors"],
        "ContributorRoles": [{"Name": n, "Role": "Author"} for n in book["authors"]],
        "CoverImageId": book["uuid"], "CrossRevisionId": book["uuid"], "EntitlementId": book["uuid"],
        "RevisionId": book["uuid"], "WorkId": book["uuid"],
        "CurrentDisplayPrice": {"CurrencyCode": "EUR", "TotalAmount": 0},
        "CurrentLoveDisplayPrice": {"TotalAmount": 0},
        "Description": book["description"],
        # Comics have a fixed layout: as EPUB3FL the Kobo shows them full screen.
        "DownloadUrls": [{"Format": "EPUB3FL" if book.get("comic") else "KEPUB", "Platform": "Generic",
                          "Size": os.path.getsize(cached[1]) if cached else book["size"],
                          "Url": "%s/download/%s/kepub" % (prefix(), book["uuid"])}],
        "ExternalIds": [], "IsEligibleForKoboLove": False, "IsInternetArchive": False,
        "IsPreOrder": False, "IsSocialEnabled": True,
        "Language": _LANGS.get(language, language[:2] if re.match(r"[a-z]{2}([-_]|$)", language) else "en"),
        "PhoneticPronunciations": {},
        "PublicationDate": (date if len(date) == 10 else date + "-01-01") + "T00:00:00Z",
        "Publisher": {"Imprint": "", "Name": book["publisher"]},
        "Title": book["title"],
    }
    if book["series"]:
        number = re.match(r"\d+(\.\d+)?", str(book["sequence"] or ""))
        data["Series"] = {"Id": str(uuid.uuid5(NAMESPACE, "series:" + book["series"])), "Name": book["series"],
                          "Number": str(book["sequence"] or ""), "NumberFloat": float(number.group(0)) if number else 0.0}
    return data


def entitlement(book, removed=False):
    return {
        "Accessibility": "Full", "ActivePeriod": {"From": ms_to_kobo(now_ms())},
        "Created": ms_to_kobo(book["added"]), "CrossRevisionId": book["uuid"], "Id": book["uuid"],
        "IsHiddenFromArchive": False, "IsLocked": False, "IsRemoved": removed,
        "LastModified": ms_to_kobo(now_ms() if removed else book["updated"]),
        "OriginCategory": "Imported", "RevisionId": book["uuid"], "Status": "Active",
    }


def item(kind, book, state=None, removed=False):
    body = {"BookEntitlement": entitlement(book, removed), "BookMetadata": metadata(book)}
    if state:
        body["ReadingState"] = state
    return {kind: body}


# -- synchronisation -----------------------------------------------------------------
def _decode(raw):
    try:
        data = json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True))
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def store_token(raw):
    """The store's token found inside `raw`, or "" if there is none.

    The real one is made of two blocks separated by a dot. A Kobo that used Calibre-Web (or the
    like) has one that wraps it: the store must only get its own, otherwise it answers 400.
    """
    if not isinstance(raw, str):
        return ""
    if "." in raw:
        return raw
    inner = (_decode(raw).get("data") or {})
    inner = inner.get("raw_kobo_store_token") if isinstance(inner, dict) else None
    return inner if isinstance(inner, str) and "." in inner else ""


def read_token(raw):
    """Our token wraps the store's, so that the Kobo only keeps one."""
    data = _decode(raw)
    if data.get("app") == "abskobo":
        return dict(data, store=store_token(data.get("store")))
    return {"device": None, "seq": None, "store": store_token(raw)}


def write_token(device_id, seq, store, more):
    data = {"app": "abskobo", "device": device_id, "seq": seq, "store": store, "more": more}
    return base64.b64encode(json.dumps(data).encode()).decode()


def wanted_books(device, snap):
    """(books it should have, collections to show, may books be removed?)"""
    chosen = json.loads(device["collections"]) if device["collections"] else None
    if chosen is None:
        return dict(snap["books"]), snap["collections"], True
    shelves = [c for c in snap["collections"] if c["id"] in chosen]
    ids = {i for c in shelves for i in c["items"]}
    # If a chosen collection is gone nothing is removed: better one book too many than an empty reader.
    return {i: b for i, b in snap["books"].items() if i in ids}, shelves, len(shelves) == len(chosen)


def local_changes(device, user, continuing):
    """-> (entries for the Kobo, operations to confirm, is there more?)"""
    library, db, config = ext("library"), ext("db"), ext("config")
    library.push_dirty(user)
    snap = library.snapshot(user, max_age=120 if continuing else 0)
    wanted, shelves, can_remove = wanted_books(device, snap)
    komga = library.komga_snapshot(user, device, max_age=120 if continuing else 0)
    wanted.update(komga["books"])
    shelves = shelves + komga["shelves"]
    progress, rows = {**library.progress_map(user), **komga["progress"]}, db.dev_items(device["id"])
    # Too many comics would push each other out of the cache before the Kobo downloads them.
    warm_comics = sum(b["comic"] for b in komga["books"].values()) <= 20
    out, ops, started = [], [], time.monotonic()

    def full():
        return len(out) >= config.batch_size or time.monotonic() - started > config.batch_seconds

    for item_id, row in rows.items():
        if item_id in wanted or item_id in snap["missing"] or item_id in komga["kept"]:
            continue
        if not (komga["complete"] if is_komga(item_id) else can_remove):
            continue
        if full():
            return out, ops, True
        old = db.one("SELECT data FROM items WHERE item_id=?", item_id)
        if old and not row["hidden"]:
            out.append(item("ChangedEntitlement", json.loads(old["data"]), removed=True))
        ops.append(["del", item_id])

    for book in sorted(wanted.values(), key=lambda b: (b["added"], b["id"])):
        row = rows.get(book["id"]) or {"file_fp": "", "meta_fp": "", "state_sig": "", "hidden": 0}
        if row["hidden"]:
            continue
        mine = progress.get(book["id"])
        sig = progress_sig(mine, book["has_audio"])
        new = row["file_fp"] != book["file_fp"]
        if not new and row["meta_fp"] == book["meta_fp"] and row["state_sig"] == sig:
            continue
        if full():
            return out, ops, True
        state = None
        if new or row["state_sig"] != sig:
            try:
                state = library.reading_state(user, device, book, mine)
            except AbsError as e:
                if not is_komga(book["id"]):
                    raise
                log.warning("'%s' left for the next sync: %s", book["title"], e)
                continue
        if new:
            if row["file_fp"]:  # replaced file: the Kobo only downloads it again if it disappears first
                out.append(item("ChangedEntitlement", book, removed=True))
            out.append(item("NewEntitlement", book, state))
            # With a whole library, only convert what actually gets downloaded.
            if warm_comics if book.get("comic") else len(wanted) <= 200:
                library.files.warm(book, library.client(user, book))
        elif row["meta_fp"] != book["meta_fp"]:
            out.append(item("ChangedEntitlement", book))
        if row["state_sig"] != sig:
            # For books it already has, the Kobo only accepts progress as a separate entry.
            out.append({"ChangedReadingState": {"ReadingState": state}})
        ops.append(["put", book["id"], {"file_fp": book["file_fp"], "meta_fp": book["meta_fp"], "state_sig": sig}])

    sent = {r["tag_id"]: r["hash"] for r in db.all("SELECT * FROM dev_tags WHERE device_id=?", device["id"])}
    current = {}
    for shelf in shelves if device["shelves"] else []:
        books = [wanted[i] for i in shelf["items"] if i in wanted and not (rows.get(i) or {}).get("hidden")]
        if not books:
            continue
        tag_id = str(uuid.uuid5(NAMESPACE, "collection:" + shelf["id"]))
        digest = current[tag_id] = _fp(shelf["name"], [b["uuid"] for b in books])
        if sent.get(tag_id) != digest:
            out.append({"ChangedTag" if tag_id in sent else "NewTag": {"Tag": {
                "Created": ms_to_kobo(shelf["created"]), "Id": tag_id, "LastModified": ms_to_kobo(now_ms()),
                "Name": shelf["name"], "Type": "UserTag",
                "Items": [{"RevisionId": b["uuid"], "Type": "ProductRevisionTagItem"} for b in books]}}})
            ops.append(["tag", tag_id, digest])
    for tag_id in set(sent) - set(current):
        if (can_remove and komga["complete"]) or not device["shelves"]:
            out.append({"DeletedTag": {"Tag": {"Id": tag_id, "LastModified": ms_to_kobo(now_ms())}}})
            ops.append(["untag", tag_id])
    return out, ops, False


@bp.get("/v1/library/sync")
def sync():
    with _guard:
        lock = _sync_locks.setdefault(g.device["id"], threading.Lock())
    with lock:
        return _sync()


def _sync():
    db = ext("db")
    token, device_id = read_token(request.headers.get(SYNC_HEADER, "")), g.device["id"]
    seq = db.one("SELECT seq FROM devices WHERE id=?", device_id)["seq"]
    if token["device"] == device_id and token["seq"] == seq:
        db.commit_pending(device_id)
    elif token["device"] == device_id and token["seq"] == seq - 1:
        db.run("UPDATE devices SET pending=NULL WHERE id=?", device_id)  # response lost: build it again
    else:
        db.reset_device(device_id)
    device = db.one("SELECT * FROM devices WHERE id=?", device_id)
    try:
        out, ops, more = local_changes(device, g.user, bool(token.get("more")))
    except AbsError as e:
        log.error("sync without the ABS books: %s", e)
        out, ops, more = [], [], False

    headers, kobo_token = {}, token["store"]
    if not more:
        r = ext("store").fetch("v1/library/sync", {SYNC_HEADER: kobo_token})
        if r is not None and r.status_code == 400 and kobo_token:
            log.warning("the Kobo store rejects the saved token: starting over with a full list")
            kobo_token = ""
            r = ext("store").fetch("v1/library/sync", {SYNC_HEADER: kobo_token})
        if r is not None and r.status_code == 401 and time.monotonic() - _last_401.get(device_id, -1e9) > 120:
            # Store credentials expired: the Kobo renews them and retries by itself. Only once,
            # so that trouble with the store never blocks the ABS books.
            _last_401[device_id] = time.monotonic()
            return Response(r.content, 401, ext("store").headers_of(r))
        if r is not None and r.status_code == 200:
            _last_401.pop(device_id, None)
            try:
                results = r.json()
                if isinstance(results, list):
                    out += results
                    kobo_token = r.headers.get(SYNC_HEADER) or kobo_token
                    headers = {k: v for k, v in r.headers.items()
                               if k.lower() in ("x-kobo-sync", "x-kobo-sync-mode", "x-kobo-recent-reads")}
            except ValueError:
                log.warning("unreadable response from the Kobo store, ignoring it")
        elif r is not None:
            code = re.search(r'"ErrorCode"\s*:\s*"([\w. -]{1,60})"', r.text)
            log.warning("the Kobo store answered %s to the sync%s", r.status_code, ": " + code.group(1) if code else "")
    else:
        headers["x-kobo-sync"] = "continue"

    agent = re.search(r"(?:Kobo Touch |eReader/)([^/)\s]+)/([\d.]+)", request.headers.get("User-Agent", ""))
    db.run("UPDATE devices SET seq=?, pending=?, last_sync=?, model=?, firmware=? WHERE id=?",
           seq + 1, json.dumps(ops), now_ms(),
           request.headers.get("x-kobo-devicemodel") or device["model"],
           agent.group(2) if agent else device["firmware"], device_id)
    headers = {k.lower(): v for k, v in headers.items()}
    headers[SYNC_HEADER] = write_token(device_id, seq + 1, kobo_token, more)
    log.info("sync of '%s': %d entries%s", device["name"], len(out), ", more to come" if "x-kobo-sync" in headers else "")
    response = jsonify(out)
    response.headers.update(headers)
    return response


@bp.get("/v1/initialization")
def initialization():
    r = ext("store").fetch("v1/initialization")
    if r is not None and r.status_code == 401:
        return Response(r.content, 401, ext("store").headers_of(r))
    resources = None
    if r is not None and r.status_code == 200:
        try:
            resources = r.json().get("Resources")
        except (ValueError, AttributeError):
            pass
    if not resources:
        if r is not None:
            log.warning("initialization: unusable %s response from the store, using the built-in one", r.status_code)
        resources = build_resources(prefix(), prefix())
    resources.update({
        "library_sync": prefix() + "/v1/library/sync",
        "image_host": prefix(),
        "image_url_template": prefix() + "/{ImageId}/{Width}/{Height}/false/image.jpg",
        "image_url_quality_template": prefix() + "/{ImageId}/{Width}/{Height}/{Quality}/{IsGreyscale}/image.jpg",
    })
    response = jsonify({"Resources": resources})
    response.headers["x-kobo-apitoken"] = "e30="
    return response


@bp.post("/v1/auth/<any(device,refresh):kind>")
def auth(kind):
    r = ext("store").fetch("v1/auth/" + kind)
    if r is not None and r.status_code < 500:
        try:
            usable = r.status_code != 200 or bool(r.json().get("AccessToken"))
        except (ValueError, AttributeError):
            usable = False
        if not usable:  # describe the response without logging its body: it may hold credentials
            log.warning("auth/%s: the store answered 200 but without a token (%s, %d bytes)", kind,
                        r.headers.get("Content-Type"), len(r.content))
        return Response(r.content, r.status_code, ext("store").headers_of(r))
    # Store disabled or unreachable: any token will do for the sync to go on.
    body = request.get_json(silent=True) or {}
    return jsonify({"AccessToken": secrets.token_urlsafe(24), "RefreshToken": secrets.token_urlsafe(24),
                    "TokenType": "Bearer", "TrackingId": str(uuid.uuid4()), "UserKey": body.get("UserKey", "")})


# -- single books ----------------------------------------------------------------------
@bp.get("/v1/library/<book_uuid>/metadata")
def book_metadata(book_uuid):
    book = own_book(book_uuid)
    return jsonify([metadata(book)]) if book else passthrough("v1/library/%s/metadata" % book_uuid)


@bp.route("/v1/library/<book_uuid>/state", methods=["GET", "PUT"])
def book_state(book_uuid):
    book, library = own_book(book_uuid), ext("library")
    if not book:
        return passthrough("v1/library/%s/state" % book_uuid)
    if request.method == "GET":
        try:
            progress = library.client(g.user, book).progress(book["id"])
            return jsonify([library.reading_state(g.user, g.device, book, progress)])
        except AbsError as e:
            return jsonify({"error": str(e)}), 502
    states = (request.get_json(silent=True) or {}).get("ReadingStates")
    if not isinstance(states, list) or not states or not isinstance(states[0], dict):
        return jsonify({"error": "missing ReadingStates"}), 400
    library.kobo_state(g.user, g.device, book, states[0])
    result = {"EntitlementId": book_uuid}
    for name in ("CurrentBookmark", "Statistics", "StatusInfo"):
        if states[0].get(name):
            result[name + "Result"] = {"Result": "Success"}
    return jsonify({"RequestResult": "Success", "UpdateResults": [result]})


@bp.delete("/v1/library/<book_uuid>")
def book_delete(book_uuid):
    book = own_book(book_uuid)
    if not book:
        return passthrough("v1/library/" + book_uuid)
    ext("db").set_dev_item(g.device["id"], book["id"], hidden=1)
    log.info("'%s' removed from '%s'; it stays in Audiobookshelf", book["title"], g.device["name"])
    return "", 204


@bp.get("/download/<book_uuid>/kepub")
def download(book_uuid):
    book = own_book(book_uuid)
    if not book:
        return jsonify({"error": "unknown book"}), 404
    try:
        _, kepub = ext("files").get(book, ext("library").client(g.user, book))
    except (AbsError, OSError, ValueError) as e:
        log.error("download of '%s' failed: %s", book["title"], e)
        return jsonify({"error": "download failed"}), 502
    return send_file(kepub, mimetype="application/epub+zip", conditional=True,
                     as_attachment=True, download_name=book["uuid"] + (".epub" if book.get("comic") else ".kepub.epub"))


@bp.get("/<image_id>/<width>/<height>/<grey>/image.jpg")
@bp.get("/<image_id>/<width>/<height>/<quality>/<grey>/image.jpg")
def cover(image_id, width, height, grey, quality=None):
    book = own_book(image_id)
    if not book:
        return ext("store").cover(image_id, width, height, g.device["relay_store"])
    # A few fixed widths: ABS resizes once and then serves from its cache.
    size = next((w for w in (360, 720, 1080) if width.isdigit() and int(width) <= w), 1080)
    try:
        r = ext("library").client(g.user, book).cover(book, size)
    except AbsError as e:
        return "", 404 if e.status == 404 else 502
    except (OSError, ValueError) as e:  # a comic whose first page is damaged
        log.warning("no cover for '%s': %s", book["title"], e)
        return "", 404
    return Response(r.content, content_type=r.headers.get("Content-Type", "image/jpeg"))


# -- shelves edited on the reader ---------------------------------------------------------
@bp.route("/v1/library/tags", methods=["POST"])
def tag_create():
    body = request.get_json(silent=True) or {}
    items = [i.get("RevisionId") for i in body.get("Items") or [] if isinstance(i, dict)]
    if not any(own_book(i) for i in items):
        return passthrough("v1/library/tags")
    return jsonify(str(uuid.uuid4())), 201  # mixed shelf created on the Kobo: it stays on the Kobo


@bp.route("/v1/library/tags/<tag_id>", methods=["PUT", "DELETE"])
@bp.route("/v1/library/tags/<tag_id>/items", methods=["POST"])
@bp.route("/v1/library/tags/<tag_id>/items/delete", methods=["POST"])
def tag_change(tag_id):
    db = ext("db")
    if db.one("SELECT 1 FROM dev_tags WHERE device_id=? AND tag_id=?", g.device["id"], tag_id):
        # Collections are managed in ABS: the next sync puts the shelf back as it is there.
        db.run("UPDATE dev_tags SET hash='' WHERE device_id=? AND tag_id=?", g.device["id"], tag_id)
        return "", 200 if request.method in ("PUT", "DELETE") else 201
    return passthrough(request.path.split("/", 3)[3])


# -- everything else ------------------------------------------------------------------------
@bp.post("/v1/analytics/event")
def analytics():
    """Usage statistics never leave the house: they include the ABS books too."""
    events = (request.get_json(silent=True) or {}).get("Events") or []
    return jsonify({"Result": "Success", "AcceptedEvents": [e["Id"] for e in events if isinstance(e, dict) and e.get("Id")],
                    "RejectedEvents": {}})


@bp.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@bp.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def passthrough(path):
    if any(own_book(u) for u in re.findall(UUID, path)):
        return jsonify({})  # the store knows nothing about our books
    return ext("store").forward(path, g.device["relay_store"]) or jsonify({})
