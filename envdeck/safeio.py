"""Safe changes to files that belong to another program: backup, then atomic replace."""
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

KEEP_BACKUPS = 20
_STAMP = re.compile(r"\.\d{8}-\d{6}(?:-\d+)?\.bak$")


class WriteError(Exception):
    """The change was not made. The message is meant for the user."""


class ConflictError(WriteError):
    """The file changed since it was read."""


def backups(path) -> list[Path]:
    """Our backups of a file, oldest first."""
    path = Path(os.path.realpath(path))
    if not path.parent.is_dir():
        return []
    return sorted(p for p in path.parent.iterdir()
                  if p.name.startswith(path.name) and _STAMP.fullmatch(p.name[len(path.name):]))


def backup(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.{stamp}.bak")
    n = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.{stamp}-{n}.bak")
        n += 1
    shutil.copy2(path, dest)
    # The oldest one is the file as it was before EnvDeck ever touched it: never drop that.
    for old in backups(path)[1:-(KEEP_BACKUPS - 1)]:
        old.unlink(missing_ok=True)
    return dest


def replace_file(path, data: bytes, expected: bytes | None) -> Path | None:
    """Atomically replace a file, keeping its mode, and return the backup made.

    `expected` is the content the change was based on (None: the file must not exist yet).
    """
    path = Path(os.path.realpath(path))  # write through symlinks, don't replace them
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        current = None
    if current != expected:
        raise ConflictError(f"{path.name} changed on disk in the meantime. Reload the game and try again.")
    if current == data:
        return None
    saved = None
    tmp = None
    try:
        if current is None:
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            saved = backup(path)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, path.stat().st_mode & 0o7777 if current is not None else 0o644)
        os.replace(tmp, path)
        tmp = None
        dirfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    except OSError as e:
        raise WriteError(f"Could not write {path}: {e.strerror or e}") from e
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return saved
