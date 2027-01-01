"""Downloads EPUBs from Audiobookshelf, converts them to KEPUB and caches them."""
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import zipfile

from . import comics
from .logs import log


class Files:
    def __init__(self, folder, kepubify, max_mb):
        self.folder, self.kepubify, self.max_bytes = folder, kepubify, max_mb * 1024 * 1024
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(folder):  # leftovers of an interrupted conversion
            if name.startswith("tmp"):
                shutil.rmtree(os.path.join(folder, name), ignore_errors=True)
        self._locks, self._guard = {}, threading.Lock()
        self._queue, self._queued = queue.Queue(), set()
        threading.Thread(target=self._worker, daemon=True).start()

    def _dir(self, book):
        return os.path.join(self.folder, "%s-%s" % (book["uuid"], book["file_fp"]))

    def cached(self, book):
        path = self._dir(book)
        if not os.path.isdir(path):
            return None
        try:
            os.utime(path)
        except OSError:
            return None
        return os.path.join(path, "original.epub"), os.path.join(path, "book.kepub.epub")

    def get(self, book, client):
        """-> (original, kepub). One conversion per book, even with concurrent requests."""
        with self._guard:
            lock = self._locks.setdefault(self._dir(book), threading.Lock())
        with lock:
            found = self.cached(book)
            if found:
                return found
            temp = tempfile.mkdtemp(prefix="tmp", dir=self.folder)
            try:
                original, kepub = os.path.join(temp, "original.epub"), os.path.join(temp, "book.kepub.epub")
                if book.get("comic"):
                    comics.build(client, book, original)
                else:
                    with client.ebook(book["id"]) as r, open(original, "wb") as f:
                        for chunk in r.iter_content(1 << 16):
                            f.write(chunk)
                if not zipfile.is_zipfile(original):
                    raise ValueError("the downloaded file is not a valid EPUB")
                if book["is_kepub"] or book.get("comic") or not self._convert(original, kepub, book):
                    os.link(original, kepub)
                os.rename(temp, self._dir(book))
            except BaseException:
                shutil.rmtree(temp, ignore_errors=True)
                raise
            self._prune(keep=self._dir(book))
            return self.cached(book)

    def _convert(self, original, kepub, book):
        try:
            done = subprocess.run([self.kepubify, "-o", kepub, original], capture_output=True, timeout=80)
        except subprocess.TimeoutExpired:
            log.warning("conversion took too long, sending the original EPUB: %s", book["title"])
        else:
            if done.returncode == 0 and os.path.exists(kepub):
                return True
            log.warning("conversion failed, sending the original EPUB: %s: %s", book["title"],
                        done.stderr.decode("utf-8", "replace")[-300:])
        if os.path.exists(kepub):
            os.unlink(kepub)
        return False

    def _prune(self, keep):
        entries = []
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if name.startswith("tmp") or path == keep:
                continue
            try:
                size = sum(e.stat().st_size for e in os.scandir(path))
                entries.append((os.stat(path).st_mtime, size, path))
            except OSError:
                continue
        total = sum(e[1] for e in entries)
        for _, size, path in sorted(entries):
            if total <= self.max_bytes:
                break
            shutil.rmtree(path, ignore_errors=True)
            total -= size

    # -- converting ahead of time, so that downloads start at once ----------------
    def warm(self, book, client):
        with self._guard:
            if self._dir(book) in self._queued or os.path.isdir(self._dir(book)):
                return
            self._queued.add(self._dir(book))
        self._queue.put((book, client))

    def _worker(self):
        while True:
            book, client = self._queue.get()
            try:
                self.get(book, client)
            except Exception as e:
                log.warning("could not prepare '%s': %s", book["title"], e)
            finally:
                with self._guard:
                    self._queued.discard(self._dir(book))
