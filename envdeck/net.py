"""Downloads with an on-disk cache, so everything keeps working offline."""
import hashlib
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import APP, __version__

DAY = 86400


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME", "")
    d = (Path(base) if base.startswith("/") else Path.home() / ".cache") / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tls() -> ssl.SSLContext:
    """The AppImage's Python only knows the Debian / Arch certificate paths; look in the others too."""
    ctx = ssl.create_default_context()
    for bundle in ("/etc/pki/tls/certs/ca-bundle.crt", "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
                   "/etc/ssl/ca-bundle.pem"):
        if not os.path.exists(ssl.get_default_verify_paths().openssl_cafile) and os.path.isfile(bundle):
            ctx.load_verify_locations(bundle)
            break
    return ctx


def download(url: str, limit=20 << 20, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"EnvDeck/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout, context=_tls()) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise OSError("response too large")
    return data


def save(path: Path, data: bytes):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def cached(name: str, url: str, ttl: float, convert=None, force=False):
    """JSON from the cache, refreshed from url when older than ttl. Returns (value, age or None, error).

    convert(bytes) -> JSON value; by default the body is JSON. A 404 is cached as null.
    On a failed download the old copy is used whatever its age.
    """
    path = cache_dir() / name
    try:
        age = time.time() - path.stat().st_mtime
        old = json.loads(path.read_bytes())
    except (OSError, ValueError):
        age = old = None
    if age is not None and 0 <= age < ttl and not force:
        return old, age, ""
    try:
        try:
            body = download(url)
            value = convert(body) if convert else json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            value = None
        save(path, json.dumps(value, ensure_ascii=False).encode())
        return value, 0, ""
    except Exception as e:  # noqa: BLE001 - offline, bad JSON, bad archive: same answer
        return old, age, str(getattr(e, "reason", e)) or type(e).__name__


def key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:20]
