"""Game identity and automatic fixes: umu-database, umu-protonfixes and Proton's own per-game list.

Fix scripts are only parsed (ast), never run.
"""
import ast
import csv
import io
import json
import os
import posixpath
import re
import tarfile
from dataclasses import dataclass, field
from pathlib import Path

from . import net

DB_URL = "https://raw.githubusercontent.com/Open-Wine-Components/umu-database/main/umu-database.csv"
FIXES_URL = "https://codeload.github.com/Open-Wine-Components/umu-protonfixes/tar.gz/refs/heads/master"
STORES = {"amazon", "battlenet", "ea", "egs", "gog", "humble", "itchio", "steam", "ubisoft", "zoomplatform"}


# --- identity ---------------------------------------------------------------

_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}


def norm(title: str) -> str:
    """Titles as they are compared: "Mortal Shell II" == "Mortal Shell 2"."""
    words = re.findall(r"[^\W_]+", re.sub(r"[™®©'’]", "", title).casefold())
    return " ".join(_ROMAN.get(w, w) for w in words)


def appid_of(umu_id: str) -> str:
    m = re.fullmatch(r"umu-(\d+)", umu_id or "")
    return m[1] if m else ""


class Database:
    def __init__(self, rows: list[list[str]]):
        self.by_code, self.by_title = {}, {}
        for title, store, code, umu_id in rows:
            self.by_code[(store, code.lower())] = umu_id
            self.by_title.setdefault(norm(title), set()).add(umu_id)

    def lookup(self, store: str, code: str, title: str) -> tuple[str, str]:
        """(umu id, how it was found)"""
        if store and code and (hit := self.by_code.get((store, code.lower()))):
            return hit, "umu-database"
        hits = self.by_title.get(norm(title), ())
        return (next(iter(hits)), "umu-database, by title") if len(hits) == 1 else ("", "")


def _read_csv(data: bytes) -> list[list[str]]:
    rows = [r[:4] for r in csv.reader(io.StringIO(data.decode("utf-8-sig"))) if len(r) >= 4 and r[3].startswith("umu-")]
    if len(rows) < 100:
        raise ValueError("unexpected umu-database content")
    return rows


def load_database(force=False) -> tuple[Database, str]:
    rows, _, err = net.cached("umu-database.json", DB_URL, 3 * net.DAY, _read_csv, force)
    return Database(rows or []), err


# --- protonfixes ------------------------------------------------------------

_ORDER = {"DISABLED": "", "NATIVE": "n", "BUILTIN": "b", "NATIVE_BUILTIN": "n,b", "BUILTIN_NATIVE": "b,n"}
_NVAPI = ("nvapi", "nvapi64", "nvcuda", "nvcuvid", "nvencodeapi", "nvencodeapi64")
_SIMPLE = {"disable_esync": ("WINEESYNC", ""), "disable_fsync": ("WINEFSYNC", ""), "disable_ntsync": ("WINENTSYNC", "")}
_WORDS = {"protontricks": "Installs {}", "append_argument": "Adds game argument {}", "replace_command": "Replaces {} with {}",
          "regedit_add": "Registry: {} {}", "set_cpu_topology_limit": "Limits the game to {} CPU cores",
          "set_cpu_topology_nosmt": "Hides SMT threads", "set_dxvk_option": "dxvk.conf: {} = {}",
          "set_ini_options": "Edits game settings file", "set_xml_options": "Edits game settings file",
          "install_eac_runtime": "Installs Easy Anti-Cheat runtime", "install_battleye_runtime": "Installs BattlEye runtime",
          "import_saves_folder": "Imports saves from another game", "set_game_drive": "Maps the game drive",
          "create_dosbox_conf": "Writes a DOSBox config", "create_dos_device": "Creates a DOS device"}


def extract(source: str) -> dict:
    """{"doc": str, "items": [[kind, key, value, conditional], ...]} with kind env / unset / dll / exe / other."""
    tree = ast.parse(source)
    items = []

    def lit(node):
        try:
            return str(ast.literal_eval(node))
        except (ValueError, TypeError, SyntaxError):
            return "‹" + " ".join(ast.unparse(node).split()) + "›"  # worked out at launch

    def call(node, cond):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "util":
            name = f.attr
        elif isinstance(f, ast.Name):
            name = f.id
        else:
            return
        a = list(node.args) + [k.value for k in node.keywords]
        if name == "set_environment" and len(a) >= 2:
            items.append(["env", lit(a[0]), lit(a[1]), cond])
        elif name == "del_environment" and a:
            items.append(["unset", lit(a[0]), "", cond])
        elif name in ("winedll_override", "wineexe_override") and len(a) >= 2:
            how = _ORDER.get(a[1].attr) if isinstance(a[1], ast.Attribute) else None
            items.append(["dll" if name == "winedll_override" else "exe", lit(a[0]), lit(a[1]) if how is None else how, cond])
        elif name in _SIMPLE:
            items.append(["env", *_SIMPLE[name], cond])
        elif name == "disable_nvapi":
            items.extend(["dll", d, "", cond] for d in _NVAPI)
        elif name in _WORDS:
            text = _WORDS[name]
            need = text.count("{}")
            items.append(["other", text.format(*[lit(x) for x in a[:need]]) if len(a) >= need else name, "", cond])

    def walk(node, cond):
        if isinstance(node, ast.Call):
            call(node, cond)
        # An environ assignment is the same thing spelled differently
        if isinstance(node, ast.Assign) and isinstance(t := node.targets[0], ast.Subscript) \
                and ast.unparse(t.value) in ("os.environ", "protonmain.g_session.env"):
            items.append(["env", lit(t.slice), lit(node.value), cond])
        inner = cond or isinstance(node, (ast.If, ast.For, ast.While, ast.IfExp, ast.ExceptHandler, ast.Match))
        for c in ast.iter_child_nodes(node):
            # the test of an `if` always runs
            walk(c, cond if isinstance(node, ast.If) and c is node.test else inner)

    walk(tree, False)
    unique = []
    for i in items:
        if i not in unique:
            unique.append(i)
    return {"doc": (ast.get_docstring(tree) or "").split("\n")[0], "items": unique}


_FIX = re.compile(r"(?:^|/)gamefixes-([a-z]+)/([^/]+)\.py$")


def _collect(sources: dict[str, str]) -> dict:
    out = {}
    for name, text in sources.items():
        m = _FIX.search(name)
        if not m or m[2] == "__init__":
            continue
        try:
            out[f"{m[1]}/{m[2]}"] = extract(text)
        except (SyntaxError, ValueError, RecursionError):
            out[f"{m[1]}/{m[2]}"] = {"doc": "This fix script could not be read", "items": []}
    return out


def _read_tar(data: bytes) -> dict:
    files, links = {}, {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:  # read in memory, nothing is unpacked
        for m in t:
            if not _FIX.search(m.name):
                continue
            if m.issym():
                links[m.name] = posixpath.normpath(posixpath.join(posixpath.dirname(m.name), m.linkname))
            elif m.isfile() and m.size < 1 << 20:
                files[m.name] = t.extractfile(m).read().decode("utf-8", "replace")
    for name, target in links.items():
        for _ in range(5):
            target = links.get(target, target)
        if target in files:
            files[name] = files[target]
    fixes = _collect(files)
    if len(fixes) < 50:
        raise ValueError("unexpected umu-protonfixes content")
    return fixes


def proton_dirs() -> list[Path]:
    h = Path.home()
    roots = [h / ".local/share/Steam/compatibilitytools.d", h / ".steam/root/compatibilitytools.d",
             h / ".var/app/com.valvesoftware.Steam/data/Steam/compatibilitytools.d",
             Path("/usr/share/steam/compatibilitytools.d"), h / ".local/share/Steam/steamapps/common"]
    seen, out = set(), []
    for r in roots:
        for p in r.glob("*/proton"):
            real = os.path.realpath(p)
            if real not in seen and p.is_file():
                seen.add(real)
                out.append(p.parent)
    return sorted(out, key=lambda p: -(p / "proton").stat().st_mtime)


def load_fixes(force=False) -> tuple[dict, str]:
    fixes, _, err = net.cached("protonfixes.json", FIXES_URL, 3 * net.DAY, _read_tar, force)
    if not fixes:  # offline on the first run: a Proton build on this machine has a copy
        for d in proton_dirs():
            files = {str(p): p.read_text("utf-8", "replace") for p in d.glob("protonfixes/gamefixes-*/*.py") if p.is_file()}
            if files:
                return _collect(files), err
    return fixes or {}, err


# --- Proton's own list ------------------------------------------------------

@dataclass
class ProtonInfo:
    flags: dict[str, list[str]] = field(default_factory=dict)  # appid -> compat options
    variables: dict[str, str] = field(default_factory=dict)    # compat option -> variable that switches it
    known: set[str] = field(default_factory=set)               # PROTON_* names any installed build reads
    source: str = ""


def parse_proton(source: str) -> tuple[dict, dict]:
    tree = ast.parse(source)
    flags, variables = {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "check_environment" \
                and len(node.args) == 2 and all(isinstance(a, ast.Constant) for a in node.args):
            variables.setdefault(node.args[1].value, node.args[0].value)
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "default_compat_config"), None)
    for node in ast.walk(fn) if fn else ():
        if not (isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
                and node.test.left.id == "appid" and isinstance(node.test.ops[0], ast.In)
                and isinstance(node.test.comparators[0], (ast.List, ast.Tuple, ast.Set))):
            continue
        ids = [e.value for e in node.test.comparators[0].elts if isinstance(e, ast.Constant)]
        for c in (c for stmt in node.body for c in ast.walk(stmt)):
            if isinstance(c, ast.Call) and ast.unparse(c.func) == "ret.add" and isinstance(c.args[0], ast.Constant):
                for i in ids:
                    flags.setdefault(str(i), []).append(c.args[0].value)
    return flags, variables


def load_proton() -> ProtonInfo:
    info = ProtonInfo()
    for d in proton_dirs():
        try:
            text = (d / "proton").read_text("utf-8", "replace")
            info.known |= set(re.findall(r"\bPROTON_[A-Z0-9_]+\b", text))
            if not info.flags:
                info.flags, info.variables = parse_proton(text)
                info.source = d.name if info.flags else ""
        except (OSError, SyntaxError, ValueError):
            continue
    return info


# --- what applies to a game -------------------------------------------------

@dataclass
class FixReport:
    script: str = ""        # "steam/1693980"
    doc: str = ""
    items: list = field(default_factory=list)
    applied: bool = False   # does the launcher's current setup trigger it?
    reason: str = ""
    flags: list[tuple[str, str]] = field(default_factory=list)  # (compat option, variable)
    flags_applied: bool = False
    set_gameid: str = ""    # setting GAMEID to this would make the fixes run


def launch_id(game, overrides) -> tuple[str, str]:
    """(game id, store) as protonfixes will see them when the launcher starts the game."""
    from .launchers import Faugus
    if game.launcher == "steam":
        return game.key, "steam"
    gid, store = overrides.get("GAMEID", ""), (overrides.get("STORE", "") or "").lower()
    if game.launcher == "heroic":
        return gid or game.umu_id or "umu-0", store or game.store
    if game.launcher == "lutris":
        return gid or overrides.get("UMU_ID", "") or (game.umu_id if game.codename else "") or "umu-default", store or game.store
    if game.runner == "Steam":
        return game.key, "steam"
    return gid or Faugus.default_gameid(game.key), store


def script_for(gid: str, store: str, fixes: dict) -> str:
    """Same choice as protonfixes' get_module_name()."""
    where = "steam" if gid.isnumeric() else store if store in STORES else "umu"
    name = f"{where}/{gid}"
    return name if name in fixes else ""


def report(game, overrides, fixes: dict, proton: ProtonInfo) -> FixReport:
    out = FixReport()
    gid, store = launch_id(game, overrides)
    current = script_for(gid, store, fixes)
    if current:
        out.script, out.applied = current, True
        out.reason = f"Runs automatically with GE-Proton, Proton-CachyOS and umu (game ID {gid})."
        if game.launcher == "steam" and re.match(r"proton[_-]?(experimental|hotfix|\d)", game.runner, re.I):
            out.applied = False
            out.reason = f"Steam starts this game with {game.runner}, which doesn't include umu-protonfixes."
    elif game.umu_id:
        wanted = script_for(game.umu_id, store, fixes)
        out.script = wanted or script_for(game.umu_id, game.store, fixes) or script_for(game.umu_id, "", fixes) \
            or (script_for(game.appid, "steam", fixes) if game.appid else "")
        if wanted:
            out.set_gameid = game.umu_id
            out.reason = f"Not running now: {game.launcher.capitalize()} starts this game as “{gid}”, which no fix is written for."
        elif out.script:
            out.reason = f"Written for the {out.script.split('/')[0]} edition, so it isn't run here. You can copy what it sets."
    if out.script:
        out.doc, out.items = fixes[out.script]["doc"], fixes[out.script]["items"]
    active = gid if gid.isnumeric() else appid_of(gid)
    out.flags = [(f, proton.variables.get(f, "")) for f in proton.flags.get(active or game.appid, [])]
    out.flags_applied = bool(out.flags and active)
    if out.flags and not active:
        out.set_gameid = game.umu_id
    return out
