"""Suggestions from other players: Lutris install scripts, the ProtonDB rating, Steam's title search."""
import re
import urllib.parse
from dataclasses import dataclass, field

from . import net
from .launchopts import NAME
from .umu import norm

# One-click must not be able to load code or break out of the launcher's own setup
_UNSAFE = re.compile(r"^(LD_.*|PATH|HOME|PYTHON.*|WINEPREFIX|WINE|WINELOADER|WINESERVER|PROTONPATH|STEAM_COMPAT_.*|"
                     r"GAMEID|UMU_ID|STORE|Steam(App|Game)Id|XDG_.*|BASH_ENV|ENV|DXVK_CONFIG_FILE|.*_LAYER_PATH|VK_ADD_.*|VK_ICD_FILENAMES|VK_DRIVER_FILES)$")


@dataclass
class Suggestion:
    title: str
    url: str
    env: dict[str, str] = field(default_factory=dict)
    dlls: dict[str, str] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)  # shown, but only to copy by hand


def slugify(title: str) -> str:
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", title.casefold())).strip("-_")


def _dict(d, *keys) -> dict:
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d if isinstance(d, dict) else {}


def parse_lutris(doc) -> list[Suggestion]:
    out = []
    for inst in (doc or {}).get("installers") or []:
        script = inst.get("script") if isinstance(inst, dict) else None
        s = Suggestion(str(inst.get("version") or inst.get("name") or "Installer"),
                       f"https://lutris.net/games/{urllib.parse.quote(str(doc.get('slug') or ''))}/") if script else None
        if not s:
            continue
        for k, v in _dict(script, "system", "env").items():
            k, v = str(k), "" if v is None else str(v)
            bad = not NAME.match(k) or _UNSAFE.match(k) or re.search(r"\$|\n|/", v)
            (s.skipped if bad else s.env)[k] = v
        for k, v in _dict(script, "wine", "overrides").items():
            how = str(v or "").replace(" ", "").replace("builtin", "b").replace("native", "n").replace("disabled", "")
            if re.fullmatch(r"[\w.*\-]+", str(k)) and how in ("", "d", "n", "b", "n,b", "b,n"):
                s.dlls[str(k)] = "" if how == "d" else how
        if (s.env or s.dlls or s.skipped) and not any((o.env, o.dlls, o.skipped) == (s.env, s.dlls, s.skipped) for o in out):
            out.append(s)
    return out


def lutris(title: str, force=False) -> tuple[list[Suggestion], str, str]:
    """(suggestions, Steam AppID of the game Lutris means, error). Remakes often share a title with the original."""
    slug = slugify(title)
    if not slug:
        return [], "", ""
    doc, _, err = net.cached(f"lutris-{net.key(slug)}.json", f"https://lutris.net/api/games/{urllib.parse.quote(slug)}",
                             7 * net.DAY, force=force)
    doc = doc if isinstance(doc, dict) else {}
    return parse_lutris(doc), str(doc.get("steamid") or ""), err


def protondb(appid: str, force=False) -> tuple[dict, str]:
    """The public summary holds ratings only. Players' launch options are on the web page, not in the API."""
    doc, _, err = net.cached(f"protondb-{int(appid)}.json",
                             f"https://www.protondb.com/api/v1/reports/summaries/{int(appid)}.json", net.DAY, force=force)
    return doc if isinstance(doc, dict) else {}, err


def steam_search(title: str) -> tuple[list[tuple[str, str]], str]:
    words = re.sub(r"[™®©]", "", title)
    doc, _, err = net.cached(f"search-{net.key(norm(title))}.json",
                             f"https://steamcommunity.com/actions/SearchApps/{urllib.parse.quote(words, safe='')}", 30 * net.DAY)
    return [(str(g["appid"]), str(g["name"])) for g in doc or [] if isinstance(g, dict) and str(g.get("appid", "")).isdigit()], err


def exact_match(title: str, hits) -> str:
    """The one AppID whose name equals the title; anything less certain is for the user to pick."""
    same = [a for a, name in hits if norm(name) == norm(title)]
    return same[0] if len(same) == 1 else ""
