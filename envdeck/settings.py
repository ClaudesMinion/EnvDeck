"""EnvDeck's own settings: which Steam AppID belongs to which non-Steam game."""
import json
import os
from pathlib import Path

from . import APP
from .net import save


def _path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    return (Path(base) if base.startswith("/") else Path.home() / ".config") / APP / "config.json"


def load() -> dict:
    try:
        doc = json.loads(_path().read_bytes())
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def set_appid(uid: str, appid: str):
    doc = load()
    ids = doc.setdefault("appids", {})
    if appid:
        ids[uid] = appid
    else:
        ids.pop(uid, None)
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    save(p, json.dumps(doc, indent=2).encode())


def resolve(game, db):
    """Fill in umu_id and appid: your own choice first, then the launcher's data, then umu-database."""
    mine = load().get("appids", {}).get(game.uid, "")
    if mine:
        game.appid, game.umu_id, game.appid_source = mine, f"umu-{mine}", "chosen by you"
    elif not game.umu_id:
        from .umu import appid_of
        game.umu_id, game.appid_source = db.lookup(game.store, game.codename, game.title)
        game.appid = appid_of(game.umu_id)
