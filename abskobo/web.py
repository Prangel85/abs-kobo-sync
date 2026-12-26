"""La pagina per collegare i Kobo. Si entra con la chiave API di Audiobookshelf."""
import ipaddress
import json
import secrets
import time

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for

from .abs import AbsClient, AbsError
from .logs import log

bp = Blueprint("web", __name__)


def ext(name):
    return current_app.extensions["abskobo"][name]


def user():
    return ext("db").one("SELECT * FROM users WHERE id=?", session.get("user", ""))


def own_device(device_id):
    return ext("db").one("SELECT * FROM devices WHERE id=? AND user_id=?", device_id, session.get("user", ""))


def proxy_name():
    """L'utente già riconosciuto dal proxy di autenticazione, se l'opzione è accesa."""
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


def open_session(user_id, name=""):
    session.clear()
    session.update(user=user_id, sso=name, csrf=secrets.token_urlsafe(24))
    session.permanent = True


def follow_proxy():
    """Tiene la sessione allineata a chi dice di essere il proxy: mai quella di un altro."""
    name = proxy_name()
    if "user" in session and session.get("sso", "") != name:
        session.clear()
    if name:
        link = ext("db").one("SELECT user_id FROM sso WHERE name=?", name)
        if not link:
            session.pop("user", None)
        elif session.get("user") != link["user_id"]:
            open_session(link["user_id"], name)


@bp.before_request
def guard():
    follow_proxy()
    if request.endpoint not in ("web.home", "web.login") and not user():
        return redirect(url_for("web.home"))
    # I moduli valgono solo se partono da questa pagina.
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf") or "-"):
            flash("La pagina era scaduta, riprova.")
            return redirect(url_for("web.home"))
    return None


@bp.after_request
def headers(response):
    response.headers.update({
        "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                   "frame-ancestors 'none'; base-uri 'none'"})
    return response


@bp.get("/")
def home():
    me = user()
    if not me:
        session.setdefault("csrf", secrets.token_urlsafe(24))
        return render_template("login.html", csrf=session["csrf"], sso=proxy_name())
    db, collections, error = ext("db"), [], None
    try:
        collections = sorted(ext("library").snapshot(me, max_age=15)["collections"], key=lambda c: c["name"].lower())
    except AbsError as e:
        error = str(e)
    devices = db.all("SELECT * FROM devices WHERE user_id=? ORDER BY id", me["id"])
    for d in devices:
        d["chosen"] = json.loads(d["collections"]) if d["collections"] else None
        counts = db.one("SELECT SUM(file_fp!='' AND hidden=0) AS here, SUM(hidden) AS hidden "
                        "FROM dev_items WHERE device_id=?", d["id"])
        d["here"], d["hidden"] = counts["here"] or 0, counts["hidden"] or 0
        d["endpoint"] = "%s/kobo/%s" % (ext("config").public_url, d["key"])
        d["when"] = time.strftime("%d/%m/%Y %H:%M", time.localtime(d["last_sync"] / 1000)) if d["last_sync"] else None
    default = {c["id"] for c in collections if c["name"].strip().lower() == "kobo"}
    return render_template("home.html", me=me, devices=devices, collections=collections, default=default,
                           error=error, csrf=session.get("csrf"), sso=proxy_name())


@bp.post("/login")
def login():
    token = request.form.get("token", "").strip()
    try:
        # Una chiave con a capo o caratteri strani non è valida e non va messa in un'intestazione.
        if not token or not token.isascii() or not token.isprintable():
            raise AbsError("chiave non valida", 401)
        me = AbsClient(ext("config").abs_url, token, 15).me()
        if not me.get("id"):
            raise AbsError("risposta senza utente", 401)
    except AbsError as e:
        log.warning("accesso rifiutato: %s", e)
        flash("Audiobookshelf non accetta questa chiave." if e.status in (401, 403) else
              "Audiobookshelf non risponde. Controlla ABS_URL.")
        return redirect(url_for("web.home"))
    ext("db").run("INSERT INTO users VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                  "token=excluded.token", me["id"], me.get("username") or "", token)
    name = proxy_name()
    if name:
        ext("db").run("INSERT OR REPLACE INTO sso VALUES(?,?)", name, me["id"])
    open_session(me["id"], name)
    return redirect(url_for("web.home"))


@bp.post("/logout")
def logout():
    if proxy_name():  # uscire dal proxy tocca al proxy: qui si toglie l'abbinamento
        ext("db").run("DELETE FROM sso WHERE name=?", proxy_name())
    session.clear()
    return redirect(url_for("web.home"))


def _choice():
    """None = tutta la libreria; altrimenti l'elenco delle collezioni."""
    return None if request.form.get("scope") == "all" else request.form.getlist("collection")


@bp.post("/devices")
def create():
    chosen = _choice()
    if chosen == []:
        flash("Scegli almeno una collezione, oppure tutta la libreria.")
        return redirect(url_for("web.home"))
    ext("db").run("INSERT INTO devices(user_id,name,key,collections,shelves) VALUES(?,?,?,?,?)",
                  session["user"], request.form.get("name", "").strip()[:60] or "Kobo",
                  secrets.token_urlsafe(24), None if chosen is None else json.dumps(chosen),
                  int("shelves" in request.form))
    flash("Kobo creato. Ora copia la riga nel lettore.")
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>")
def update(device_id):
    device, chosen = own_device(device_id), _choice()
    if not device:
        return redirect(url_for("web.home"))
    if chosen == []:
        flash("Scegli almeno una collezione, oppure tutta la libreria.")
        return redirect(url_for("web.home"))
    ext("db").run("UPDATE devices SET collections=?, shelves=? WHERE id=?",
                  None if chosen is None else json.dumps(chosen), int("shelves" in request.form), device_id)
    flash("Salvato. Le modifiche arrivano al prossimo sync.")
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>/restore")
def restore(device_id):
    if own_device(device_id):
        ext("db").run("DELETE FROM dev_items WHERE device_id=? AND hidden=1", device_id)
        flash("I libri tolti torneranno al prossimo sync.")
    return redirect(url_for("web.home"))


@bp.post("/devices/<int:device_id>/delete")
def delete(device_id):
    if own_device(device_id):
        ext("db").delete_device(device_id)
        flash("Kobo scollegato. Rimetti l'indirizzo originale nel lettore.")
    return redirect(url_for("web.home"))
