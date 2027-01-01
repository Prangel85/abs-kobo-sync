#!/bin/sh
# Starts a disposable Komga with the test libraries and prints its API key.
# Usage: start_komga.sh FOLDER   (an empty folder). Needs docker, rar and the Python packages of the project.
set -e
url=http://localhost:25600
python "$(dirname "$0")/comics.py" "$1"
docker run -d --name komga -p 25600:25600 -v "$1:/books" "${KOMGA_IMAGE:-gotson/komga:latest}" >/dev/null
curl -sSf --retry 60 --retry-delay 1 --retry-all-errors "$url/api/v1/claim" >/dev/null 2>&1
curl -sSf -X POST "$url/api/v1/claim" -H "X-Komga-Email: a@example.com" -H "X-Komga-Password: pw123456" >/dev/null
python - "$url" <<'PY'
import sys
import time

import requests

url, auth = sys.argv[1], ("a@example.com", "pw123456")


def call(method, path, **kw):
    r = requests.request(method, url + path, auth=auth, **kw)
    r.raise_for_status()
    return r.json()


flags = dict.fromkeys((
    "importComicInfoBook", "importComicInfoSeries", "importComicInfoCollection", "importComicInfoReadList",
    "importComicInfoSeriesAppendVolume", "importEpubBook", "importEpubSeries", "importMylarSeries",
    "importLocalArtwork", "analyzeDimensions", "scanCbx", "scanPdf", "scanEpub"), True)
flags |= dict.fromkeys((
    "importBarcodeIsbn", "scanForceModifiedTime", "repairExtensions", "convertToCbz", "emptyTrashAfterScan",
    "hashFiles", "hashPages", "hashKoreader", "scanOnStartup"), False)
for name in ("Manga", "Misti"):
    call("POST", "/api/v1/libraries", json={
        "name": name, "root": "/books/" + name, "seriesCover": "FIRST", "scanInterval": "DISABLED",
        "scanDirectoryExclusions": [], **flags})
for _ in range(90):
    books = call("POST", "/api/v1/books/list?unpaged=true", json={})["content"]
    if len(books) == 7 and all(b["media"]["status"] == "READY" for b in books):
        break
    time.sleep(1)
else:
    sys.exit("Komga did not finish reading the test libraries")
print(call("POST", "/api/v2/users/me/api-keys", json={"comment": "test"})["key"])
PY
