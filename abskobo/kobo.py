"""Il protocollo di sincronizzazione del Kobo, sotto /kobo/<chiave del dispositivo>/."""
import base64
import json
import os
import re
import secrets
import threading
import time
import uuid

from flask import Blueprint, Response, current_app, g, jsonify, redirect, request, send_file

from .abs import NAMESPACE, AbsError, _fp, ms_to_kobo, progress_sig
from .library import now_ms
from .logs import log
from .resources import build_resources
from .store import Store

SYNC_HEADER = "x-kobo-synctoken"
CATEGORY = "00000000-0000-0000-0000-000000000001"
COVER_CDN = "https://cdn.kobo.com/book-images"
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
        return jsonify({"error": "dispositivo sconosciuto"}), 401
    g.user = ext("db").one("SELECT * FROM users WHERE id=?", g.device["user_id"])
    return None


@bp.after_request
def _private(response):
    # Le copertine finiscono in .jpg: senza questo Cloudflare le terrebbe nella cache pubblica.
    response.headers["Cache-Control"] = "private, no-transform, max-age=%d" % (
        86400 if request.path.endswith("image.jpg") and response.status_code == 200 else 0)
    return response


def prefix():
    return "%s/kobo/%s" % (ext("config").public_url, g.device["key"])


def own_book(book_uuid):
    """Il libro, se è uno di quelli dati a questo lettore. Altrimenti è del negozio."""
    if not re.fullmatch(UUID, book_uuid or ""):
        return None
    book = ext("library").book_by_uuid(book_uuid)
    if not book:
        return None
    db, device_id = ext("db"), g.device["id"]
    pending = json.loads((db.one("SELECT pending FROM devices WHERE id=?", device_id) or {}).get("pending") or "[]")
    if any(op[0] == "put" and op[1] == book["id"] for op in pending):
        db.commit_pending(device_id)  # chiede un libro dell'ultima risposta: quindi l'ha ricevuta
    return book if db.dev_item(device_id, book["id"]) else None


# -- descrizione dei libri ---------------------------------------------------------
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
        "DownloadUrls": [{"Format": "KEPUB", "Platform": "Generic",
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


# -- sincronizzazione ----------------------------------------------------------------
def _decode(raw):
    try:
        data = json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True))
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def store_token(raw):
    """Il token dello store contenuto in `raw`, o "" se non c'è.

    Quello vero è fatto di due blocchi separati da un punto. Un Kobo che prima usava Calibre-Web
    (o simili) ne ha uno che lo avvolge: allo store va dato solo il suo, altrimenti risponde 400.
    """
    if not isinstance(raw, str):
        return ""
    if "." in raw:
        return raw
    inner = (_decode(raw).get("data") or {})
    inner = inner.get("raw_kobo_store_token") if isinstance(inner, dict) else None
    return inner if isinstance(inner, str) and "." in inner else ""


def read_token(raw):
    """Il nostro token avvolge quello del negozio, così il Kobo ne conserva uno solo."""
    data = _decode(raw)
    if data.get("app") == "abskobo":
        return dict(data, store=store_token(data.get("store")))
    return {"device": None, "seq": None, "store": store_token(raw)}


def write_token(device_id, seq, store, more):
    data = {"app": "abskobo", "device": device_id, "seq": seq, "store": store, "more": more}
    return base64.b64encode(json.dumps(data).encode()).decode()


def wanted_books(device, snap):
    """(libri da avere, collezioni da mostrare, si può rimuovere?)"""
    chosen = json.loads(device["collections"]) if device["collections"] else None
    if chosen is None:
        return dict(snap["books"]), snap["collections"], True
    shelves = [c for c in snap["collections"] if c["id"] in chosen]
    ids = {i for c in shelves for i in c["items"]}
    # Se una collezione scelta è sparita non si toglie nulla: meglio un libro in più che il lettore vuoto.
    return {i: b for i, b in snap["books"].items() if i in ids}, shelves, len(shelves) == len(chosen)


def local_changes(device, user, continuing):
    """-> (elementi per il Kobo, operazioni da confermare, ce n'è ancora?)"""
    library, db, config = ext("library"), ext("db"), ext("config")
    library.push_dirty(user)
    snap = library.snapshot(user, max_age=120 if continuing else 0)
    wanted, shelves, can_remove = wanted_books(device, snap)
    progress, rows = library.progress_map(user), db.dev_items(device["id"])
    out, ops, started = [], [], time.monotonic()

    def full():
        return len(out) >= config.batch_size or time.monotonic() - started > config.batch_seconds

    for item_id, row in rows.items():
        if item_id in wanted or item_id in snap["missing"] or not can_remove:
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
        if new:
            if row["file_fp"]:  # file sostituito: il Kobo lo riscarica solo se prima sparisce
                out.append(item("ChangedEntitlement", book, removed=True))
            out.append(item("NewEntitlement", book, library.reading_state(user, device, book, mine)))
            if len(wanted) <= 200:  # con una libreria intera si converte solo ciò che si scarica
                library.files.warm(book, library.client(user))
        elif row["meta_fp"] != book["meta_fp"]:
            out.append(item("ChangedEntitlement", book))
        if row["state_sig"] != sig:
            # Per i libri già presenti il Kobo accetta il progresso solo come voce a sé.
            state = library.reading_state(user, device, book, mine)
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
        if can_remove or not device["shelves"]:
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
        db.run("UPDATE devices SET pending=NULL WHERE id=?", device_id)  # risposta persa: si rifà
    else:
        db.reset_device(device_id)
    device = db.one("SELECT * FROM devices WHERE id=?", device_id)
    try:
        out, ops, more = local_changes(device, g.user, bool(token.get("more")))
    except AbsError as e:
        log.error("sync senza i libri di ABS: %s", e)
        out, ops, more = [], [], False

    headers, kobo_token = {}, token["store"]
    if not more:
        r = ext("store").fetch("v1/library/sync", {SYNC_HEADER: kobo_token})
        if r is not None and r.status_code == 400 and kobo_token:
            log.warning("lo store Kobo non accetta il token salvato: riparto da un elenco completo")
            kobo_token = ""
            r = ext("store").fetch("v1/library/sync", {SYNC_HEADER: kobo_token})
        if r is not None and r.status_code == 401 and time.monotonic() - _last_401.get(device_id, -1e9) > 120:
            # Credenziali del negozio scadute: il Kobo le rinnova e riprova da solo. Una volta sola,
            # così un problema con il negozio non blocca i libri di ABS.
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
                log.warning("risposta del negozio non leggibile, la ignoro")
        elif r is not None:
            code = re.search(r'"ErrorCode"\s*:\s*"([\w. -]{1,60})"', r.text)
            log.warning("lo store Kobo ha risposto %s al sync%s", r.status_code, ": " + code.group(1) if code else "")
    else:
        headers["x-kobo-sync"] = "continue"

    agent = re.search(r"\(Kobo Touch ([^/)]+)/([\d.]+)\)", request.headers.get("User-Agent", ""))
    db.run("UPDATE devices SET seq=?, pending=?, last_sync=?, model=?, firmware=? WHERE id=?",
           seq + 1, json.dumps(ops), now_ms(),
           request.headers.get("x-kobo-devicemodel") or device["model"],
           agent.group(2) if agent else device["firmware"], device_id)
    headers = {k.lower(): v for k, v in headers.items()}
    headers[SYNC_HEADER] = write_token(device_id, seq + 1, kobo_token, more)
    log.info("sync di «%s»: %d elementi%s", device["name"], len(out), ", continua" if "x-kobo-sync" in headers else "")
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
            log.warning("inizializzazione: risposta %s dello store non utilizzabile, uso quella interna", r.status_code)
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
        if not usable:  # si descrive la risposta senza scriverne il contenuto: può avere credenziali
            log.warning("auth/%s: lo store ha risposto 200 ma senza token (%s, %d byte)", kind,
                        r.headers.get("Content-Type"), len(r.content))
        return Response(r.content, r.status_code, ext("store").headers_of(r))
    # Negozio spento o irraggiungibile: basta un token qualunque perché il sync prosegua.
    body = request.get_json(silent=True) or {}
    return jsonify({"AccessToken": secrets.token_urlsafe(24), "RefreshToken": secrets.token_urlsafe(24),
                    "TokenType": "Bearer", "TrackingId": str(uuid.uuid4()), "UserKey": body.get("UserKey", "")})


# -- singoli libri ---------------------------------------------------------------------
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
            progress = library.client(g.user).progress(book["id"])
            return jsonify([library.reading_state(g.user, g.device, book, progress)])
        except AbsError as e:
            return jsonify({"error": str(e)}), 502
    states = (request.get_json(silent=True) or {}).get("ReadingStates")
    if not isinstance(states, list) or not states or not isinstance(states[0], dict):
        return jsonify({"error": "ReadingStates mancante"}), 400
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
    log.info("«%s» tolto da «%s»; in Audiobookshelf resta", book["title"], g.device["name"])
    return "", 204


@bp.get("/download/<book_uuid>/kepub")
def download(book_uuid):
    book = own_book(book_uuid)
    if not book:
        return jsonify({"error": "libro sconosciuto"}), 404
    try:
        _, kepub = ext("files").get(book, ext("library").client(g.user))
    except (AbsError, OSError, ValueError) as e:
        log.error("download di «%s» non riuscito: %s", book["title"], e)
        return jsonify({"error": "download non riuscito"}), 502
    return send_file(kepub, mimetype="application/epub+zip", conditional=True,
                     as_attachment=True, download_name=book["uuid"] + ".kepub.epub")


@bp.get("/<image_id>/<width>/<height>/<grey>/image.jpg")
@bp.get("/<image_id>/<width>/<height>/<quality>/<grey>/image.jpg")
def cover(image_id, width, height, grey, quality=None):
    book = own_book(image_id)
    if not book:
        if not ext("config").store_proxy:
            return "", 404
        return redirect("%s/%s/%s/%s/false/image.jpg" % (COVER_CDN, image_id, width, height), 307)
    # Poche larghezze fisse: ABS ridimensiona una volta sola e poi usa la sua cache.
    size = next((w for w in (360, 720, 1080) if width.isdigit() and int(width) <= w), 1080)
    try:
        r = ext("library").client(g.user).cover(book["id"], size)
    except AbsError as e:
        return "", 404 if e.status == 404 else 502
    return Response(r.content, content_type=r.headers.get("Content-Type", "image/jpeg"))


# -- scaffali modificati dal lettore ------------------------------------------------------
@bp.route("/v1/library/tags", methods=["POST"])
def tag_create():
    body = request.get_json(silent=True) or {}
    items = [i.get("RevisionId") for i in body.get("Items") or [] if isinstance(i, dict)]
    if not any(own_book(i) for i in items):
        return passthrough("v1/library/tags")
    return jsonify(str(uuid.uuid4())), 201  # scaffale misto creato sul Kobo: resta sul Kobo


@bp.route("/v1/library/tags/<tag_id>", methods=["PUT", "DELETE"])
@bp.route("/v1/library/tags/<tag_id>/items", methods=["POST"])
@bp.route("/v1/library/tags/<tag_id>/items/delete", methods=["POST"])
def tag_change(tag_id):
    db = ext("db")
    if db.one("SELECT 1 FROM dev_tags WHERE device_id=? AND tag_id=?", g.device["id"], tag_id):
        # Le collezioni si gestiscono in ABS: al prossimo sync lo scaffale torna come là.
        db.run("UPDATE dev_tags SET hash='' WHERE device_id=? AND tag_id=?", g.device["id"], tag_id)
        return "", 200 if request.method in ("PUT", "DELETE") else 201
    return passthrough(request.path.split("/", 3)[3])


# -- tutto il resto -------------------------------------------------------------------------
@bp.post("/v1/analytics/event")
def analytics():
    """Le statistiche d'uso non lasciano casa: contengono anche i libri di ABS."""
    events = (request.get_json(silent=True) or {}).get("Events") or []
    return jsonify({"Result": "Success", "AcceptedEvents": [e["Id"] for e in events if isinstance(e, dict) and e.get("Id")],
                    "RejectedEvents": {}})


@bp.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@bp.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def passthrough(path):
    if any(own_book(u) for u in re.findall(UUID, path)):
        return jsonify({})  # il negozio non conosce i nostri libri
    return ext("store").forward(path) or jsonify({})
