"""Is a launcher running? One look at /proc, taken right before a write."""
import os
from pathlib import Path


def _is(launcher: str, argv: list[str], comm: str) -> bool:
    names = [os.path.basename(a) for a in argv[:3]]
    if launcher == "steam":
        return comm == "steam" or names[:1] == ["steam"]
    if launcher == "lutris":
        return comm == "lutris" or "lutris" in names
    if launcher == "heroic":
        # Arch runs it as "electron .../heroic-games-launcher/app.asar"
        return (names[:1] in (["heroic"], ["Heroic"])
                or any(a.endswith("app.asar") and "heroic" in a.lower() for a in argv[:4])
                or names[:1] != [] and names[0].startswith("Heroic-") and names[0].endswith(".AppImage"))
    if launcher == "faugus":
        # The backup daemon only reads games.json, so it doesn't count.
        for a, b in zip(argv, argv[1:]):
            if a == "-m" and b.split(".")[0] == "faugus":
                return b != "faugus.backup_daemon"
        return "faugus-launcher" in names and "--daemon" not in argv
    return False


def running(launcher: str, proc="/proc") -> bool:
    me = os.getpid()
    for d in Path(proc).iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            argv = [a.decode(errors="replace") for a in (d / "cmdline").read_bytes().split(b"\0") if a]
            comm = (d / "comm").read_text(errors="replace").strip()
        except OSError:
            continue
        if argv and _is(launcher, argv, comm):
            return True
    return False
