"""The page for pairing Kobos. Sign in with an Audiobookshelf API key."""
import ipaddress
import json
import secrets
import time
from datetime import datetime, timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from .abs import AbsClient, AbsError
from .i18n import language, t
from .komga import KomgaClient
from .logs import log

bp = Blueprint("web", __name__)
NOT_RESPONDING = "Audiobookshelf is not responding. Check that it is running and that ABS_URL is correct."
KOMGA_NOT_RESPONDING = "Komga is not responding. Check that it is running and that KOMGA_URL is correct."


@bp.app_context_processor
def translations():
    return {"t": t, "lang": language()}


def ext(name):
    return current_app.extensions["abskobo"][name]


def user():
    """Who is signed in. The cookie alone is not enough: signing out also cancels it on the server."""
    return ext("db").one("SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.id=? AND u.id=? "
                         "AND s.expires>?", session.get("sid", ""), session.get("user", ""), int(time.time()))


def own_device(device_id):
    return ext("db").one("SELECT * FROM devices WHERE id=? AND user_id=?", device_id, session.get("user", ""))


def proxy_name():
    """The user already identified by the auth proxy, if the option is on."""
    config = ext("config")
    if not config.auth_header:
        return ""
    if config.auth_trusted:
        try:
            peer = ipaddress.ip_address(request.remote_addr or "")
        except ValueError:
            return ""
        if not any(peer in network for network in config.auth_trusted):
            return ""
    return request.headers.get(config.auth_header, "").strip()[:200]


def close_session():
    ext("db").run("DELETE FROM sessions WHERE id=? OR expires<?", session.get("sid", ""), int(time.time()))
    session.clear()


def open_session(user_id, name=""):
    close_session()
    sid = secrets.token_urlsafe(32)
    ext("db").run("INSERT INTO sessions VALUES(?,?,?)", sid, user_id,
                  int(time.time() + current_app.permanent_session_lifetime.total_seconds()))
    session.update(user=user_id, sid=sid, sso=name, csrf=secrets.token_urlsafe(24))
    session.permanent = True


def follow_proxy():
    """Keeps the session in line with who the proxy says it is: never someone else's."""
    name = proxy_name()
    if "user" in session and session.get("sso", "") != name:
        close_session()
    if name:
        link = ext("db").one("SELECT user_id FROM sso WHERE name=?", name)
        if not link:
            session.pop("user", None)
        elif session.get("user") != link["user_id"] or not user():
            open_session(link["user_id"], name)


@bp.before_request
def guard():
    follow_proxy()
    if request.endpoint not in ("web.home", "web.login", "web.privacy") and not user():
        return redirect(url_for("web.home"))
    # Forms are only valid when submitted from this page.
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("csrf", "").encode("utf-8", "replace"),
                                      (session.get("csrf") or secrets.token_hex()).encode()):
            flash(t("This page had expired, please try again."), "error")
            return redirect(url_for("web.home"))
    return None


@bp.after_request
def headers(response):
    response.headers.update({
        "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; "
                                   "frame-ancestors 'none'; base-uri 'none'"})
    return response


def _when(moment):
    then, today = datetime.fromtimestamp(moment), datetime.now().date()
    if then.date() == today:
        return t("Last sync today at %s") % then.strftime("%H:%M")
    if then.date() == today - timedelta(days=1):
        return t("Last sync yesterday at %s") % then.strftime("%H:%M")
    return t("Last sync %s") % then.strftime("%d/%m/%Y %H:%M" if language() == "it" else "%Y-%m-%d %H:%M")


@bp.get("/")
def home():
    me = user()
    if not me:
        session.setdefault("csrf", secrets.token_urlsafe(24))
        return render_template("login.html", csrf=session["csrf"], sso=proxy_name())
    db, collections, error, komga_ok = ext("db"), [], None, True
    try:
        collections = sorted(ext("library").snapshot(me, max_age=15)["collections"], key=lambda c: c["name"].lower())
    except AbsError as e:
        log.warning("collections not available: %s", e)
        error = t("Audiobookshelf no longer accepts your key. Sign out and enter a new one."
                  if e.status in (401, 403) else NOT_RESPONDING)
    abs_ok = not error
    komga, boxes, client = ext("config").komga_url, [], ext("library").komga(me)
    if client:
        try:
            boxes = [dict(c, id=i) for i, c in client.containers().items()]
        except AbsError as e:
            log.warning("Komga lists not available: %s", e)
            komga_ok = False
            error = error or t("Komga refused your key. Try again in a few minutes: your choices and books are safe. Only if it "
                               "goes on, disconnect Komga, enter a new key and choose the lists again."
                               if e.status in (401, 403) else KOMGA_NOT_RESPONDING)
    order = {"readlist": 0, "collection": 1, "library": 2}
    boxes.sort(key=lambda c: (order[c["kind"]], c["name"].lower()))
    devices = db.all("SELECT * FROM devices WHERE user_id=? ORDER BY id", me["id"])
    for d in devices:
        d["chosen"] = json.loads(d["collections"]) if d["collections"] else None
        d["komga"] = json.loads(d["komga"] or "[]")
        counts = db.one("SELECT SUM(file_fp!='' AND hidden=0) AS here, SUM(hidden) AS hidden "
                        "FROM dev_items WHERE device_id=?", d["id"])
        d["here"], d["hidden"] = counts["here"] or 0, counts["hidden"] or 0
        d["firmware6"] = (d["firmware"] or "").split(".")[0].isdigit() and int(d["firmware"].split(".")[0]) >= 6
        d["endpoint"] = "%s/kobo/%s" % (ext("config").public_url, d["key"])
        d["when"] = _when(d["last_sync"] / 1000) if d["last_sync"] else None
    default = {c["id"] for c in collections if c["name"].strip().lower() == "kobo"}
    return render_template("home.html", me=me, devices=devices, collections=collections, default=default,
                           error=error, csrf=session.get("csrf"), sso=proxy_name(),
                           abs_ok=abs_ok, komga_ok=komga_ok,
                           store_proxy=ext("config").store_proxy,
                           komga=komga, komga_on=bool(client), boxes=boxes)


@bp.post("/login")
def login():
    token = request.form.get("token", "").strip()
    try:
        # A key with line breaks or odd characters is invalid and must not end up in a header.
        if not token or not token.isascii() or not token.isprintable():
            raise AbsError("malformed key", 401)
        me = AbsClient(ext("config").abs_url, token, 15).me()
        if not me.get("id"):
            raise AbsError("response without a user", 401)
    except AbsError as e:
        log.warning("sign-in rejected: %s", e)
        flash(t("Audiobookshelf does not accept this key.") if e.status in (401, 403) else t(NOT_RESPONDING), "error")
        return redirect(url_for("web.home"))
    ext("db").run("INSERT INTO users VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                  "token=excluded.token", me["id"], me.get("username") or "", token)
    name = proxy_name()
    if name:
        ext("db").run("INSERT OR REPLACE INTO sso VALUES(?,?)", name, me["id"])
    open_session(me["id"], name)
    return redirect(url_for("web.home"))


@bp.post("/komga")
def komga_connect():
    key = request.form.get("key", "").strip()
    if not ext("config").komga_url:
        return redirect(url_for("web.home"))
    try:
        if not key or not key.isascii() or not key.isprintable():
            raise AbsError("malformed key", 401)
        if not KomgaClient(ext("config").komga_url, key, 15).me().get("id"):
            raise AbsError("response without a user", 401)
    except AbsError as e:
        log.warning("Komga key rejected: %s", e)
        flash(t("Komga does not accept this key.") if e.status in (401, 403) else t(KOMGA_NOT_RESPONDING),
              "error")
        return redirect(url_for("web.home"))
    ext("db").run("INSERT OR REPLACE INTO komga VALUES(?,?)", session["user"], key)
    flash(t("Komga connected. Now choose what to sync for each Kobo."))
    return redirect(url_for("web.home"))


@bp.post("/komga/disconnect")
def komga_disconnect():
    ext("db").run("DELETE FROM komga WHERE user_id=?", session["user"])
    ext("db").run("UPDATE devices SET komga=NULL WHERE user_id=?", session["user"])
    flash(t("Komga disconnected. Its books will leave the Kobo at the next sync."))
    return redirect(url_for("web.home"))


@bp.post("/logout")
def logout():
    if proxy_name():  # signing out of the proxy is up to the proxy: this only removes the link
        ext("db").run("DELETE FROM sso WHERE name=?", proxy_name())
    close_session()
    return redirect(url_for("web.home"))


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html", contact=ext("config").privacy_contact,
                           store_proxy=ext("config").store_proxy)


@bp.post("/account/delete")
def delete_account():
    ext("db").delete_user(session["user"])
    close_session()
    flash(t("Your data has been deleted. Put the original address back on your Kobos."))
    return redirect(url_for("web.home"))


def _choice():
    """None = the whole library; otherwise the list of collections."""
    return None if request.form.get("scope") == "all" else request.form.getlist("collection")


def _komga_choice():
    return [c for c in request.form.getlist("komga") if c.split(":")[0] in ("library", "collection", "readlist")]


@bp.post("/devices")
def create():
    chosen = _choice()
    if chosen == [] and not _komga_choice():
        flash(t("Choose at least one collection, or the whole library."), "error")
        return redirect(url_for("web.home"))
    ext("db").run("INSERT INTO devices(user_id,name,key,collections,shelves,komga) VALUES(?,?,?,?,?,?)",
                  session["user"], request.form.get("name", "").strip()[:60] or "Kobo",
                  secrets.token_urlsafe(24), None if chosen is None else json.dumps(chosen),
                  int("shelves" in request.form), json.dumps(_komga_choice()))
    flash(t("Kobo added. Now copy the line to the reader."))
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>")
def update(device_id):
    device, chosen = own_device(device_id), _choice()
    if not device:
        return redirect(url_for("web.home"))
    if chosen == [] and not _komga_choice():
        flash(t("Choose at least one collection, or the whole library."), "error")
        return redirect(url_for("web.home"))
    ext("db").run("UPDATE devices SET collections=?, shelves=?, komga=? WHERE id=?",
                  None if chosen is None else json.dumps(chosen), int("shelves" in request.form),
                  json.dumps(_komga_choice()), device_id)
    flash(t("Saved. Changes will arrive at the next sync."))
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>/compatibility")
def compatibility(device_id):
    if own_device(device_id):
        ext("db").run("UPDATE devices SET relay_store=? WHERE id=?", int("relay_store" in request.form), device_id)
        flash(t("Saved. Changes will arrive at the next sync."))
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>/restore")
def restore(device_id):
    if own_device(device_id):
        ext("db").run("DELETE FROM dev_items WHERE device_id=? AND hidden=1", device_id)
        flash(t("The removed books will come back at the next sync."))
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>/delete")
def delete(device_id):
    if own_device(device_id):
        ext("db").delete_device(device_id)
        flash(t("Kobo unpaired. Put the original address back on the reader."))
    return redirect(url_for("web.home"))
