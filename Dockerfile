FROM python:3.12-slim
ARG KEPUBIFY=v4.0.4
# kepubify converts EPUBs to the Kobo's native format. Version and checksums are pinned.
RUN python - <<PY
import hashlib, os, platform, urllib.request
name, digest = {
    "x86_64": ("64bit", "37d7628d26c5c906f607f24b36f781f306075e7073a6fe7820a751bb60431fc5"),
    "aarch64": ("arm64", "5a15b8f6f6a96216c69330601bca29638cfee50f7bf48712795cff88ae2d03a3"),
}[platform.machine()]
data = urllib.request.urlopen("https://github.com/pgaskin/kepubify/releases/download/$KEPUBIFY/kepubify-linux-" + name).read()
assert hashlib.sha256(data).hexdigest() == digest, "kepubify: checksum mismatch"
open("/usr/local/bin/kepubify", "wb").write(data)
os.chmod("/usr/local/bin/kepubify", 0o755)
PY
WORKDIR /app
COPY pyproject.toml LICENSE THIRD_PARTY_LICENSES.txt ./
COPY abskobo ./abskobo
RUN pip install --no-cache-dir . && useradd --uid 1000 --create-home app && mkdir /data && chown app /data
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=8484
USER app
VOLUME /data
EXPOSE 8484
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8484/health', timeout=4)"]
# Python as the main process ignores SIGTERM: Docker would wait 10 seconds and kill it
STOPSIGNAL SIGINT
CMD ["python", "-m", "abskobo"]
