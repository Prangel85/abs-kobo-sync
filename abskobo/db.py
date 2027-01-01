"""Bridge state: who the users are, which Kobos they have, what is on each one."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT, token TEXT);
CREATE TABLE IF NOT EXISTS sso(name TEXT PRIMARY KEY, user_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS devices(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, name TEXT, key TEXT UNIQUE,
  collections TEXT, shelves INTEGER DEFAULT 1, last_sync INTEGER, model TEXT, firmware TEXT,
  seq INTEGER DEFAULT 0, pending TEXT, src_style TEXT DEFAULT 'full');
CREATE TABLE IF NOT EXISTS dev_items(
  device_id INTEGER, item_id TEXT, file_fp TEXT DEFAULT '', meta_fp TEXT DEFAULT '',
  state_sig TEXT DEFAULT '', reported INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0,
  PRIMARY KEY(device_id, item_id));
CREATE TABLE IF NOT EXISTS dev_tags(device_id INTEGER, tag_id TEXT, hash TEXT, PRIMARY KEY(device_id, tag_id));
CREATE TABLE IF NOT EXISTS states(
  user_id TEXT, item_id TEXT, kobo TEXT, modified INTEGER, abs_sig TEXT, dirty INTEGER DEFAULT 0,
  device_id INTEGER, PRIMARY KEY(user_id, item_id));
CREATE TABLE IF NOT EXISTS items(item_id TEXT PRIMARY KEY, uuid TEXT UNIQUE, stamp TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS komga(user_id TEXT PRIMARY KEY, key TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires INTEGER NOT NULL);
"""
# Columns added after the first release: created on existing databases too.
COLUMNS = [("devices", "relay_store", "INTEGER DEFAULT 0"), ("devices", "komga", "TEXT")]


class DB:
    def __init__(self, path):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = threading.RLock()
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(SCHEMA)
        for table, column, kind in COLUMNS:
            if column not in {r["name"] for r in self.all("PRAGMA table_info(%s)" % table)}:
                self.run("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, kind))
        if path != ":memory:":
            os.chmod(path, 0o600)  # holds the Audiobookshelf API keys

    def all(self, sql, *args):
        with self._lock:
            return [dict(r) for r in self._con.execute(sql, args).fetchall()]

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def run(self, sql, *args):
        with self._lock:
            return self._con.execute(sql, args).lastrowid

    @contextmanager
    def tx(self):
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self
            except BaseException:
                self._con.execute("ROLLBACK")
                raise
            self._con.execute("COMMIT")

    # -- device/book rows -------------------------------------------------------
    def dev_items(self, device_id):
        return {r["item_id"]: r for r in self.all("SELECT * FROM dev_items WHERE device_id=?", device_id)}

    def dev_item(self, device_id, item_id):
        return self.one("SELECT * FROM dev_items WHERE device_id=? AND item_id=?", device_id, item_id)

    def set_dev_item(self, device_id, item_id, **fields):
        allowed = {"file_fp", "meta_fp", "state_sig", "reported", "hidden"}
        if not set(fields) <= allowed:
            raise ValueError("unknown fields")
        with self._lock:
            self.run("INSERT OR IGNORE INTO dev_items(device_id,item_id) VALUES(?,?)", device_id, item_id)
            if fields:
                cols = ",".join(k + "=?" for k in fields)
                self.run("UPDATE dev_items SET " + cols + " WHERE device_id=? AND item_id=?",
                         *fields.values(), device_id, item_id)

    # -- confirming what was sent -----------------------------------------------
    def commit_pending(self, device_id):
        """The reader received the last response: what it contained is now on the reader."""
        with self.tx():
            row = self.one("SELECT pending FROM devices WHERE id=?", device_id)
            for op in json.loads((row or {}).get("pending") or "[]"):
                if op[0] == "put":
                    self.set_dev_item(device_id, op[1], **op[2])
                elif op[0] == "del":
                    self.run("DELETE FROM dev_items WHERE device_id=? AND item_id=?", device_id, op[1])
                elif op[0] == "tag":
                    self.run("INSERT OR REPLACE INTO dev_tags VALUES(?,?,?)", device_id, op[1], op[2])
                elif op[0] == "untag":
                    self.run("DELETE FROM dev_tags WHERE device_id=? AND tag_id=?", device_id, op[1])
            self.run("UPDATE devices SET pending=NULL WHERE id=?", device_id)

    def reset_device(self, device_id):
        """The reader started from scratch: send everything again, but remember what it had."""
        with self.tx():
            self.run("UPDATE dev_items SET file_fp='',meta_fp='',state_sig='' WHERE device_id=?", device_id)
            self.run("DELETE FROM dev_tags WHERE device_id=?", device_id)
            self.run("UPDATE devices SET pending=NULL WHERE id=?", device_id)

    def delete_user(self, user_id):
        """Everything known about a user. Shared data on books stays: it says nothing about people."""
        for device in self.all("SELECT id FROM devices WHERE user_id=?", user_id):
            self.delete_device(device["id"])
        with self.tx():
            for table in ("states", "komga", "sso", "sessions"):
                self.run("DELETE FROM " + table + " WHERE user_id=?", user_id)
            self.run("DELETE FROM users WHERE id=?", user_id)

    def delete_device(self, device_id):
        with self.tx():
            for table in ("dev_items", "dev_tags", "states"):
                self.run("DELETE FROM " + table + " WHERE device_id=?", device_id)
            self.run("DELETE FROM devices WHERE id=?", device_id)
