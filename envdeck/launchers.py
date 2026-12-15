"""Find the games of each launcher, and read and write their per-game settings.

Every adapter speaks the same `Overrides`: variables, a wrapper command and game arguments.
"""
import hashlib
import json
import os
import re
import shlex
import sqlite3
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import launchopts as lo
from . import procs, vdfedit
from .launchopts import EnvVar
from .safeio import ConflictError, WriteError, replace_file

DLL_KEY = "WINEDLLOVERRIDES"


@dataclass
class Install:
    launcher: str
    flavor: str  # native / flatpak / snap
    root: Path   # where the per-game settings live
    data: Path   # where the game list lives


@dataclass
class Game:
    launcher: str
    flavor: str
    key: str            # the launcher's own id
    title: str
    config: Path        # file that holds the per-game settings
    store: str = ""     # umu store name: steam, gog, egs, amazon, ... or "" when unknown
    codename: str = ""  # the store's id for the game
    appid: str = ""     # Steam AppID, filled in by the resolver for other stores
    umu_id: str = ""
    appid_source: str = ""
    icon: str = ""
    path: str = ""
    runner: str = ""
    install: Install | None = field(default=None, repr=False)

    @property
    def uid(self) -> str:
        return f"{self.launcher}:{self.flavor}:{self.key}"


@dataclass
class Overrides:
    env: list[EnvVar] = field(default_factory=list)
    wrapper: str = ""
    args: str = ""
    locked: str = ""     # why variables can't be edited (empty: they can)
    inherited: list[tuple[str, str, str]] = field(default_factory=list)  # key, value, where from
    note: str = ""

    def same(self, other: "Overrides") -> bool:
        return (self.env, self.wrapper, self.args) == (other.env, other.wrapper, other.args)

    def get(self, key: str, default=None):
        return next((v.value for v in reversed(self.env) if v.key == key), default)


def _home() -> Path:
    return Path.home()


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v.startswith("/") else _home() / default


def _unique(installs: list[Install]) -> list[Install]:
    seen, out = set(), []
    for i in installs:
        real = (i.launcher, os.path.realpath(i.root), os.path.realpath(i.data))
        if real not in seen:
            seen.add(real)
            out.append(i)
    return out


def _json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


class Adapter:
    name = ""
    label = ""

    def installs(self) -> list[Install]:
        raise NotImplementedError

    def games(self, install: Install) -> list[Game]:
        raise NotImplementedError

    def _load(self, game: Game, data: bytes | None) -> Overrides:
        raise NotImplementedError

    def _store(self, game: Game, data: bytes | None, old: Overrides, new: Overrides) -> bytes:
        raise NotImplementedError

    @staticmethod
    def _bytes(game: Game) -> bytes | None:
        try:
            return game.config.read_bytes()
        except FileNotFoundError:
            return None

    @staticmethod
    def _equal(a: Overrides, b: Overrides) -> bool:
        return a.same(b)

    def read(self, game: Game) -> Overrides:
        return self._load(game, self._bytes(game))

    def preview(self, game: Game, o: Overrides) -> str:
        """The settings as the launcher stores them, for display."""
        parts = [v.text() for v in o.env] + [o.wrapper, "<game>", o.args]
        return " ".join(p for p in parts if p)

    def write(self, game: Game, loaded: Overrides, new: Overrides) -> Path | None:
        """Save `new`, which was edited from `loaded`. Returns the backup made."""
        if procs.running(self.name):
            raise WriteError(f"{self.label} is running and would overwrite the change when it exits. "
                             f"Close {self.label}, then apply again.")
        for v in new.env:
            if not lo.NAME.match(v.key):
                raise WriteError(f"“{v.key}” is not a valid variable name.")
            if "\n" in v.value or "\0" in v.value:
                raise WriteError(f"The value of {v.key} contains a line break.")
        data = self._bytes(game)
        try:
            current = self._load(game, data)
            if not current.same(loaded):
                raise ConflictError(f"{game.title}'s settings were changed by another program. Reload and try again.")
            if current.same(new):
                return None
            if current.locked and current.env != new.env:
                raise WriteError(current.locked)
            out = self._store(game, data, current, new)
            # Read our own output back before it goes anywhere near the disk
            check = self._load(game, out)
        except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as e:
            raise WriteError(f"{game.config.name} has a layout EnvDeck doesn't understand ({e}). Nothing was written.") from e
        # A locked line was edited as plain text and may well parse into variables now
        if not loaded.locked and not self._equal(check, new):
            raise WriteError("These settings would not read back the same from the launcher's file. Nothing was written.")
        return replace_file(game.config, out, data)


# --- Steam ------------------------------------------------------------------

_STEAM_TOOLS = re.compile(r"^(Steam Linux Runtime|Proton( |$)|Steamworks Common|SteamVR)", re.I)


class Steam(Adapter):
    name, label = "steam", "Steam"

    def installs(self):
        h = _home()
        flat, snap = h / ".var/app/com.valvesoftware.Steam", h / "snap/steam/common"
        found = [("native", _xdg("XDG_DATA_HOME", ".local/share") / "Steam"), ("native", h / ".steam/steam"),
                 ("native", h / ".steam/root"), ("flatpak", flat / ".local/share/Steam"),
                 ("flatpak", flat / "data/Steam"), ("snap", snap / ".local/share/Steam")]
        return _unique([Install("steam", f, p, p) for f, p in found if (p / "steamapps").is_dir()])

    @staticmethod
    def localconfig(root: Path) -> Path | None:
        """The settings file of the account that used Steam last."""
        files = [p for p in root.glob("userdata/*/config/localconfig.vdf")
                 if p.parts[-3].isdigit() and p.parts[-3] != "0"]
        if not files:
            return None
        try:
            users = vdfedit.parse((root / "config/loginusers.vdf").read_text("utf-8", "replace"))
            for u in vdfedit.child(users, "users").value:
                if vdfedit.get(u.value, ["MostRecent"]) == "1":
                    uid = str(int(u.key) & 0xFFFFFFFF)
                    for p in files:
                        if p.parts[-3] == uid:
                            return p
        except (OSError, ValueError, AttributeError):
            pass
        return max(files, key=lambda p: p.stat().st_mtime)

    @staticmethod
    def _tools(root: Path) -> dict[str, str]:
        """AppID -> chosen compatibility tool ("0" is the default)."""
        try:
            nodes = vdfedit.parse((root / "config/config.vdf").read_text("utf-8", "surrogateescape"))
        except (OSError, ValueError):
            return {}
        m = vdfedit.find(nodes, ["InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping"])
        return {n.key: vdfedit.get(n.value, ["name"], "") for n in m.value} if m and isinstance(m.value, list) else {}

    def games(self, install):
        root = install.root
        config = self.localconfig(root)
        if not config:
            return []
        libs = [root]
        try:
            nodes = vdfedit.parse((root / "steamapps/libraryfolders.vdf").read_text("utf-8", "surrogateescape"))
            libs += [Path(p) for n in nodes[0].value if isinstance(n.value, list) and (p := vdfedit.get(n.value, ["path"]))]
        except (OSError, ValueError, IndexError):
            pass
        tools, out = self._tools(root), {}
        for lib in {os.path.realpath(p) for p in libs}:
            for acf in Path(lib).glob("steamapps/appmanifest_*.acf"):
                try:
                    n = vdfedit.parse(acf.read_text("utf-8", "replace"))[0].value
                except (OSError, ValueError, IndexError):
                    continue
                appid, name = vdfedit.get(n, ["appid"], ""), vdfedit.get(n, ["name"], "")
                if not appid.isdigit() or _STEAM_TOOLS.match(name):
                    continue
                art = sorted((root / "appcache/librarycache" / appid).glob("*.jpg"), key=lambda p: -len(p.stem))
                icon = next((str(p) for p in art if re.fullmatch(r"[0-9a-f]{40}", p.stem)), "")
                out[appid] = Game("steam", install.flavor, appid, name, config, "steam", appid, appid, f"umu-{appid}",
                                  "Steam", icon, str(Path(lib) / "steamapps/common" / vdfedit.get(n, ["installdir"], "")),
                                  tools.get(appid) or tools.get("0", ""), install)
        return list(out.values())

    @staticmethod
    def _path(appid):
        return ["UserLocalConfigStore", "Software", "Valve", "Steam", "apps", appid, "LaunchOptions"]

    def _load(self, game, data):
        text = (data or b"").decode("utf-8", "surrogateescape")
        line = vdfedit.get(vdfedit.parse(text), self._path(game.key), "")
        o = lo.parse_steam(line)
        out = Overrides(o.env, o.wrapper, o.args)
        if o.complex:
            out = Overrides([], "", line, locked="The launch options are a small shell script, so EnvDeck only edits "
                                                 "them as one line of text.")
        elif not o.has_command and any(lo._ASSIGN.match(w) for w in line.split()):
            out.note = ("These launch options have no %command%, so Steam passes them to the game as arguments "
                        "instead of setting variables.")
        return out

    def _line(self, new: Overrides, old_line: str) -> str:
        if new.locked:
            return new.args
        o = lo.parse_steam(old_line)
        return lo.render_steam(lo.LaunchOptions(new.env, new.wrapper, new.args, o.has_command, via_env=o.via_env))

    def _store(self, game, data, old, new):
        if data is None:
            raise WriteError("Steam's localconfig.vdf is missing. Start Steam once first.")
        text = data.decode("utf-8", "surrogateescape")
        path = self._path(game.key)
        line = self._line(new, vdfedit.get(vdfedit.parse(text), path, ""))
        return vdfedit.set_value(text, path, line).encode("utf-8", "surrogateescape")

    def preview(self, game, o):
        return o.args if o.locked else lo.render_steam(lo.LaunchOptions(o.env, o.wrapper, o.args))


# --- Lutris -----------------------------------------------------------------

class Lutris(Adapter):
    name, label = "lutris", "Lutris"
    _STORES = {"gog": "gog", "egs": "egs", "amazon": "amazon", "humblebundle": "humble", "ubisoft": "ubisoft",
               "ea_app": "ea", "itchio": "itchio", "battlenet": "battlenet", "steam": "steam", "zoomplatform": "zoomplatform"}

    def installs(self):
        flat = _home() / ".var/app/net.lutris.Lutris"
        out = []
        for flavor, conf, data in (("native", _xdg("XDG_CONFIG_HOME", ".config"), _xdg("XDG_DATA_HOME", ".local/share")),
                                   ("flatpak", flat / "config", flat / "data")):
            conf, data = conf / "lutris", data / "lutris"
            if (data / "pga.db").is_file():
                # Lutris moved its settings to the data dir; the old dir wins while it exists
                out.append(Install("lutris", flavor, conf if conf.is_dir() else data, data))
        return out

    def games(self, install):
        db = install.data / "pga.db"
        try:
            con = sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True)
            try:
                rows = con.execute("SELECT name, slug, runner, configpath, service, service_id, directory "
                                   "FROM games WHERE installed = 1").fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return []
        out = []
        for name, slug, runner, configpath, service, sid, directory in rows:
            if not configpath or "/" in configpath:
                continue
            store = self._STORES.get(service or "", "")
            icon = next((str(p) for p in (install.data / "coverart" / f"{slug}.jpg",
                                          install.data / "banners" / f"{slug}.jpg") if p.is_file()), "")
            g = Game("lutris", install.flavor, configpath, name or slug, install.root / "games" / f"{configpath}.yml",
                     store, str(sid or "") if store else "", icon=icon, path=directory or "", runner=runner or "", install=install)
            if store == "steam" and g.codename.isdigit():
                g.appid, g.umu_id, g.appid_source = g.codename, f"umu-{g.codename}", "Lutris"
            out.append(g)
        return out

    @staticmethod
    def _section(doc, key) -> dict:
        v = doc.get(key)
        return v if isinstance(v, dict) else {}

    @staticmethod
    def _how(v) -> str:
        v = str(v or "").replace(" ", "").replace("builtin", "b").replace("native", "n").replace("disabled", "")
        return "" if v == "d" else v

    def _env_of(self, doc, runner) -> list[EnvVar]:
        env = self._section(self._section(doc, "system"), "env")
        out = [EnvVar(str(k), str(v)) for k, v in env.items() if not (runner == "wine" and k == DLL_KEY)]
        dlls = self._section(self._section(doc, "wine"), "overrides") if runner == "wine" else {}
        if dlls:
            out.append(EnvVar(DLL_KEY, lo.render_dlls({str(k): self._how(v) for k, v in dlls.items()})))
        return out

    @staticmethod
    def _equal(a, b):
        """Lutris keeps variables in a mapping: no order, one value per name."""
        def flat(o):
            env = {v.key: v.value for v in o.env}
            return {k: v for k, v in env.items() if k != DLL_KEY}, lo.parse_dlls(env.get(DLL_KEY, "")), o.wrapper, o.args
        return flat(a) == flat(b)

    def _yaml(self, data: bytes | None) -> dict:
        doc = yaml.safe_load((data or b"").decode("utf-8")) or {}
        if not isinstance(doc, dict):
            raise ValueError("not a mapping")
        return doc

    def _load(self, game, data):
        doc = self._yaml(data)
        system = self._section(doc, "system")
        out = Overrides(self._env_of(doc, game.runner), str(system.get("prefix_command") or ""),
                        str(self._section(doc, "game").get("args") or ""))
        root = game.install.root if game.install else game.config.parent.parent
        for path, where in ((root / "system.yml", "Lutris preferences"),
                            (root / "runners" / f"{game.runner}.yml", f"{game.runner} runner options")):
            try:
                doc = self._yaml(path.read_bytes())
            except (OSError, ValueError, yaml.YAMLError):
                continue
            out.inherited += [(v.key, v.value, where) for v in self._env_of(doc, game.runner)]
        return out

    def _store(self, game, data, old, new):
        doc = self._yaml(data)

        def put(section, key, value):
            s = doc.get(section)
            if not isinstance(s, dict):
                if not value:
                    return
                s = doc[section] = {}
            if value:
                s[key] = value
            else:
                s.pop(key, None)

        if new.env != old.env:
            before = self._section(self._section(doc, "system"), "env")
            wine = game.runner == "wine"
            env = {v.key: before[v.key] if str(before.get(v.key)) == v.value else v.value
                   for v in new.env if not (wine and v.key == DLL_KEY)}
            put("system", "env", env)
            if wine:
                had = self._section(self._section(doc, "wine"), "overrides")
                dlls = lo.parse_dlls(new.get(DLL_KEY, ""))
                # "disabled" is how Lutris itself spells an empty override
                put("wine", "overrides", {k: had[k] if k in had and self._how(had[k]) == v else v or "disabled"
                                          for k, v in dlls.items()})
        if new.wrapper != old.wrapper:
            put("system", "prefix_command", new.wrapper)
        if new.args != old.args:
            put("game", "args", new.args)
        return yaml.safe_dump(doc, default_flow_style=False).encode()  # same call as Lutris makes


# --- Heroic -----------------------------------------------------------------

class Heroic(Adapter):
    name, label = "heroic", "Heroic"
    ENV = "enviromentOptions"  # sic: Heroic's spelling

    def installs(self):
        flat = _home() / ".var/app/com.heroicgameslauncher.hgl/config"
        return [Install("heroic", f, p / "heroic", p / "heroic")
                for f, p in (("native", _xdg("XDG_CONFIG_HOME", ".config")), ("flatpak", flat))
                if (p / "heroic").is_dir()]

    def games(self, install):
        root, found = install.root, {}

        def add(app, title, store, info=None):
            if not app or "/" in app or app in found:
                return
            art = ""
            if info:
                # Heroic names its image cache by the sha256 of the URL
                for url in (info.get("art_square"), info.get("art_cover")):
                    p = root / "images-cache" / hashlib.sha256(str(url).encode()).hexdigest()
                    if url and p.is_file():
                        art = str(p)
                        break
            where = ((info or {}).get("install") or {}).get("install_path") or ""
            found[app] = Game("heroic", install.flavor, app, title or app, root / "GamesConfig" / f"{app}.json",
                              store, app if store else "", icon=art, path=where, install=install)

        for lib, key, store in (("legendary", "library", "egs"), ("gog", "games", "gog"),
                                ("nile", "library", "amazon"), ("zoom", "games", "zoomplatform")):
            doc = _json(root / "store_cache" / f"{lib}_library.json", {})
            infos = {g.get("app_name"): g for g in doc.get(key, []) if isinstance(g, dict)} if isinstance(doc, dict) else {}
            names = {a for a, g in infos.items() if g.get("is_installed")}
            # The cached library can lag behind; the installed lists are the truth
            if lib == "legendary":
                for p in (root / "legendaryConfig/legendary/installed.json", root.parent / "legendary/installed.json"):
                    doc = _json(p, {})
                    for app, g in doc.items() if isinstance(doc, dict) else ():
                        if isinstance(g, dict) and not g.get("is_dlc"):
                            names.add(app)
                            infos.setdefault(app, {"title": g.get("title"), "install": g})
            elif lib == "nile":
                doc = _json(root / "nile_config/nile/installed.json", [])
                names |= {g.get("id") for g in doc if isinstance(g, dict)} if isinstance(doc, list) else set()
            else:
                doc = _json(root / f"{lib}_store/installed.json", {})
                for g in doc.get("installed", []) if isinstance(doc, dict) else ():
                    if isinstance(g, dict) and not g.get("is_dlc"):
                        names.add(g.get("appName"))
            for app in names:
                if app and app != "gog-redist":
                    info = infos.get(app) or {}
                    add(app, info.get("title"), store, info)
        doc = _json(root / "sideload_apps/library.json", {})
        for g in doc.get("games", []) if isinstance(doc, dict) else ():
            if isinstance(g, dict):
                add(g.get("app_name"), g.get("title"), "", g)
        return list(found.values())

    @staticmethod
    def _doc(data: bytes | None) -> dict:
        doc = json.loads(data) if data and data.strip() else {}
        if not isinstance(doc, dict):
            raise ValueError("not an object")
        return doc

    def _defaults(self, game) -> dict:
        root = game.install.root if game.install else game.config.parent.parent
        doc = _json(root / "config.json", {})
        d = doc.get("defaultSettings") if isinstance(doc, dict) else None
        return d if isinstance(d, dict) else {}

    @staticmethod
    def _pairs(rows) -> list[EnvVar]:
        return [EnvVar(str(r["key"]), str(r.get("value", ""))) for r in rows or [] if isinstance(r, dict) and r.get("key")]

    @staticmethod
    def _wrap(rows) -> str:
        return " ".join(" ".join(p for p in (lo.quote(str(r.get("exe", ""))), str(r.get("args") or "")) if p)
                        for r in rows or [] if isinstance(r, dict) and r.get("exe"))

    def _load(self, game, data):
        own = self._doc(data).get(game.key) or {}
        base = self._defaults(game)
        pick = {**{k: base.get(k) for k in (self.ENV, "wrapperOptions", "launcherArgs")}, **own}
        out = Overrides(self._pairs(pick[self.ENV]), self._wrap(pick["wrapperOptions"]), str(pick["launcherArgs"] or ""))
        if self.ENV not in own and out.env:
            out.note = ("These variables come from Heroic's global settings. A game's own list replaces the global one, "
                        "so the first change saves a copy of them for this game.")
        return out

    def _store(self, game, data, old, new):
        doc = self._doc(data)
        own = doc.get(game.key)
        if not isinstance(own, dict):
            own = {}
            doc = {game.key: own, **{k: v for k, v in doc.items() if k != game.key}}
            doc.setdefault("version", "v0")
            doc.setdefault("explicit", True)
        if new.env != old.env:
            own[self.ENV] = [{"key": v.key, "value": v.value} for v in new.env]
        if new.wrapper != old.wrapper:
            try:
                words = shlex.split(new.wrapper)
            except ValueError as e:
                raise WriteError(f"Wrapper command: {e}") from e
            own["wrapperOptions"] = [{"exe": words[0], "args": new.wrapper.strip()[
                lo._word(new.wrapper.strip(), 0)[1]:].strip()}] if words else []
        if new.args != old.args:
            own["launcherArgs"] = new.args
        return json.dumps(doc, indent=2, ensure_ascii=False).encode()


# --- Faugus -----------------------------------------------------------------

class Faugus(Adapter):
    name, label = "faugus", "Faugus"

    def installs(self):
        flat = _home() / ".var/app/io.github.Faugus.faugus-launcher"
        out = []
        for flavor, conf, data in (("native", _xdg("XDG_CONFIG_HOME", ".config"), _xdg("XDG_DATA_HOME", ".local/share")),
                                   ("flatpak", flat / "config", flat / "data")):
            conf, data = conf / "faugus-launcher", data / "faugus-launcher"
            # Older versions kept games.json with the settings
            where = next((d for d in (data, conf) if (d / "games.json").is_file()), None)
            if where:
                out.append(Install("faugus", flavor, conf, where))
        return out

    @staticmethod
    def default_gameid(key: str) -> str:
        """What Faugus passes to umu when the game has no GAMEID of its own."""
        return f"umu-faugus{zlib.crc32(key.encode()):08x}"

    def games(self, install):
        path, out = install.data / "games.json", []
        doc = _json(path, [])
        for g in doc if isinstance(doc, list) else ():
            if not isinstance(g, dict) or not g.get("gameid"):
                continue
            icon = g.get("icon") or ""
            epic = g.get("epic_app") or ""
            game = Game("faugus", install.flavor, g["gameid"], g.get("title") or g["gameid"], path,
                        "egs" if epic else "", epic, icon=icon if os.path.isfile(icon) else "",
                        path=g.get("path") or "", runner=g.get("runner") or "", install=install)
            if game.runner == "Steam" and game.path.isdigit():
                game.store, game.codename, game.appid = "steam", game.path, game.path
                game.umu_id, game.appid_source = f"umu-{game.path}", "Faugus"
            out.append(game)
        return out

    @staticmethod
    def _find(game, data) -> tuple[list, dict]:
        doc = json.loads(data or b"[]")
        hits = [g for g in doc if isinstance(g, dict) and g.get("gameid") == game.key]
        if len(hits) != 1:
            raise ValueError(f"{len(hits)} entries for {game.key}")
        return doc, hits[0]

    def _load(self, game, data):
        _, g = self._find(game, data)
        text = g.get("launch_arguments") or ""
        o = lo.parse_faugus(text)
        out = Overrides(o.env, o.wrapper, g.get("game_arguments") or "")
        if o.complex:
            out.locked = "The launch arguments have unbalanced quotes; fix them as text below first."
        if game.install:
            rows = _json(game.install.root / "envar.json", [])
            for line in rows if isinstance(rows, list) else ():
                k, sep, v = str(line).partition("=")
                if sep and k.strip():
                    out.inherited.append((k.strip(), v.strip(), "Faugus global variables"))
        for key, on in (("PROTON_PREFER_SDL", g.get("sdl_enabled")), ("PROTON_ENABLE_WAYLAND", g.get("wayland")),
                        ("PROTON_USE_WOW64", g.get("wow64"))):
            if on:
                out.inherited.append((key, "1", "switch in this game's Faugus settings"))
        return out

    def _store(self, game, data, old, new):
        doc, g = self._find(game, data)
        if (new.env, new.wrapper) != (old.env, old.wrapper):
            g["launch_arguments"] = lo.render_faugus(lo.LaunchOptions(env=new.env, wrapper=new.wrapper))
        if new.args != old.args:
            g["game_arguments"] = new.args
        return json.dumps(doc, indent=4, ensure_ascii=False).encode()  # same call as Faugus makes


ADAPTERS: dict[str, Adapter] = {a.name: a for a in (Steam(), Lutris(), Heroic(), Faugus())}


def discover() -> tuple[list[Install], list[Game], list[str]]:
    """Everything that's installed. A launcher that can't be read is reported, not fatal."""
    installs, games, problems = [], [], []
    for a in ADAPTERS.values():
        for i in a.installs():
            installs.append(i)
            try:
                games += a.games(i)
            except Exception as e:  # noqa: BLE001 - one broken launcher must not hide the others
                problems.append(f"{a.label}: {type(e).__name__}: {e}")
    return installs, sorted(games, key=lambda g: g.title.casefold()), problems


def duplicates(pairs) -> list[tuple[str, list[str]]]:
    """Variables set more than once with different values: only the last one counts."""
    seen: dict[str, list[str]] = {}
    for k, v in pairs:
        seen.setdefault(k, []).append(v)
    return [(k, v) for k, v in seen.items() if len(set(v)) > 1]
