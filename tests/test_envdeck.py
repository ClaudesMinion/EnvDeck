"""Run with:  python3 -m unittest discover -s tests"""
import io
import json
import os
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from envdeck import catalog, community, net, procs, safeio, settings, umu, vdfedit  # noqa: E402
from envdeck import launchers as L  # noqa: E402
from envdeck import launchopts as lo  # noqa: E402
from envdeck.launchopts import EnvVar  # noqa: E402

VDF = '''"UserLocalConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"SurveyDate"\t\t"2026-01-01"
\t\t\t\t"apps"
\t\t\t\t{
\t\t\t\t\t"10"
\t\t\t\t\t{
\t\t\t\t\t\t"LastPlayed"\t\t"5"
\t\t\t\t\t\t"LaunchOptions"\t\t"A=\\"x y\\" gamemoderun %command% -novid"
\t\t\t\t\t\t"cloud"
\t\t\t\t\t\t{
\t\t\t\t\t\t\t"state"\t\t"C:\\\\x"
\t\t\t\t\t\t}
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t}
\t}
\t"after"\t\t"keep é"
}
'''
PATH = L.Steam._path


class LaunchStrings(unittest.TestCase):
    def test_steam_split(self):
        o = lo.parse_steam('A=1 B="x y" gamemoderun mangohud gamescope -W 1920 -f -- %command% -novid +fps_max 0')
        self.assertEqual([(v.key, v.value) for v in o.env], [("A", "1"), ("B", "x y")])
        self.assertEqual(o.wrapper, "gamemoderun mangohud gamescope -W 1920 -f --")
        self.assertEqual(o.args, "-novid +fps_max 0")
        self.assertFalse(o.complex)

    def test_steam_round_trip(self):
        for s in ("", "-novid", "%command%  -a", "A=1 %command%", "A='b c' x -- %command% \"q r\" --z=1",
                  "env A=1 gamemoderun %command%", "A=$HOME/x B=a\\ b %command%", "mangohud --dlsym %command%",
                  "X= %command%", 'VKD3D_CONFIG=dxr,dxr11 gamescope -W 1 -- env C=2 %command%'):
            o = lo.parse_steam(s)
            self.assertFalse(o.complex, s)
            self.assertEqual(lo.render_steam(o), " ".join(s.split(" ")) if "  " not in s else "%command% -a", s)

    def test_shell_scripts_are_locked(self):
        for s in ("A=1; B=2 %command%", "foo && %command%", 'bash -c "x %command%"', "A=$(date) %command%",
                  "A='x %command%", '"%command%" -x', "echo `id` %command%"):
            self.assertTrue(lo.parse_steam(s).complex, s)

    def test_args_without_command_stay_args(self):
        o = lo.parse_steam("A=1 -novid")
        self.assertEqual((o.env, o.args), ([], "A=1 -novid"))
        o.env.append(EnvVar("B", "2"))
        self.assertEqual(lo.render_steam(o), "B=2 %command% A=1 -novid")

    def test_quote(self):
        import shlex
        for v in ("", "a", "a b", "it's", '"', "a;b", "n,b;x=", "é"):
            self.assertEqual(shlex.split(lo.quote(v)) or [""], [v])
        self.assertEqual(lo.quote("$HOME/a b"), '"$HOME/a b"')

    def test_faugus(self):
        s = "A=1\ngamescope -W 10 --\nB='x y'\nGAMEID=umu-5"
        o = lo.parse_faugus(s)
        self.assertEqual([(v.key, v.value) for v in o.env], [("A", "1"), ("B", "x y"), ("GAMEID", "umu-5")])
        self.assertEqual(o.wrapper, "gamescope -W 10 --")
        self.assertEqual(lo.render_faugus(o), "A=1\nB='x y'\nGAMEID=umu-5\ngamescope -W 10 --")
        self.assertTrue(lo.parse_faugus("A='x").complex)

    def test_dlls(self):
        self.assertEqual(lo.parse_dlls("a,b=n,b;c="), {"a": "n,b", "b": "n,b", "c": ""})
        self.assertEqual(lo.merge_dlls("a,b=n,b", {"b": "n", "c": ""}), "a=n,b;b=n;c=")
        self.assertEqual(lo.merge_dlls("a = n ,b", {"a": "n,b"}), "a = n ,b")


class Vdf(unittest.TestCase):
    def test_change_touches_one_value(self):
        new = vdfedit.set_value(VDF, PATH("10"), 'Q="\\" %command%')
        self.assertEqual(vdfedit.get(vdfedit.parse(new), PATH("10")), 'Q="\\" %command%')
        a, b = VDF.splitlines(), new.splitlines()
        self.assertEqual([i for i, (x, y) in enumerate(zip(a, b)) if x != y], [14])
        self.assertEqual(len(a), len(b))

    def test_remove_and_add_back(self):
        gone = vdfedit.set_value(VDF, PATH("10"), "")
        self.assertNotIn("LaunchOptions", gone)
        self.assertEqual(len(gone.splitlines()), len(VDF.splitlines()) - 1)
        again = vdfedit.set_value(gone, PATH("10"), "x")
        self.assertEqual(vdfedit.get(vdfedit.parse(again), PATH("10")), "x")

    def test_new_game_and_case_and_crlf(self):
        for text in (VDF, VDF.replace('"apps"', '"Apps"'), VDF.replace("\n", "\r\n"), "\ufeff" + VDF):
            new = vdfedit.set_value(text, PATH("99"), "A=1 %command%")
            self.assertEqual(vdfedit.get(vdfedit.parse(new), PATH("99")), "A=1 %command%")
            self.assertEqual(new.lower().count('"apps"'), 1)
            self.assertEqual("\r\n" in text, "\n" not in new.replace("\r\n", ""))

    def test_broken_file_raises(self):
        for bad in (VDF[:-3], VDF + "}", '"a"', '"a" "b" "c"'):
            with self.assertRaises(vdfedit.VdfError):
                vdfedit.parse(bad)


class SafeIo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = Path(self.tmp.name) / "a.json"
        self.f.write_bytes(b"old")
        os.chmod(self.f, 0o600)

    def test_replace(self):
        bak = safeio.replace_file(self.f, b"new", b"old")
        self.assertEqual((self.f.read_bytes(), bak.read_bytes()), (b"new", b"old"))
        self.assertEqual(self.f.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list(self.f.parent.iterdir())), 2)

    def test_conflict_and_no_change(self):
        with self.assertRaises(safeio.ConflictError):
            safeio.replace_file(self.f, b"new", b"other")
        with self.assertRaises(safeio.ConflictError):
            safeio.replace_file(self.f, b"new", None)
        self.assertIsNone(safeio.replace_file(self.f, b"old", b"old"))
        self.assertEqual(len(list(self.f.parent.iterdir())), 1)

    def test_symlink_kept(self):
        link = self.f.with_name("link")
        link.symlink_to(self.f)
        safeio.replace_file(link, b"new", b"old")
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.f.read_bytes(), b"new")

    def test_old_backups_pruned_but_first_kept(self):
        other = self.f.with_name("a.json.mine.bak")
        other.write_bytes(b"theirs")
        prev = b"old"
        for i in range(30):
            new = str(i).encode()
            safeio.replace_file(self.f, new, prev)
            prev = new
        b = safeio.backups(self.f)
        self.assertLessEqual(len(b), safeio.KEEP_BACKUPS + 1)
        self.assertIn(b"old", [p.read_bytes() for p in b])
        self.assertTrue(other.exists())


class Adapters(unittest.TestCase):
    """Each adapter against a home folder laid out like the real thing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        for p in (mock.patch.dict(os.environ, {**env, "HOME": str(self.home)}, clear=True),
                  mock.patch.object(procs, "running", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def put(self, path, content):
        p = self.home / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes)
                      else (content if isinstance(content, str) else json.dumps(content)).encode())
        return p

    def only(self, launcher):
        a = L.ADAPTERS[launcher]
        (i,) = a.installs()
        return a, {g.key: g for g in a.games(i)}

    def edit(self, a, g, env=(), **kw):
        old, new = a.read(g), a.read(g)
        for k, v in env:
            new.env = [e for e in new.env if e.key != k] + ([EnvVar(k, v)] if v is not None else [])
        for k, v in kw.items():
            setattr(new, k, v)
        return a.write(g, old, new)

    def steam(self, base=".local/share/Steam"):
        self.put(f"{base}/steamapps/appmanifest_10.acf", '"AppState"\n{\n"appid" "10"\n"name" "Ten"\n"installdir" "ten"\n}')
        self.put(f"{base}/steamapps/appmanifest_20.acf", '"AppState"\n{\n"appid" "20"\n"name" "Twenty"\n}')
        self.put(f"{base}/steamapps/appmanifest_30.acf", '"AppState"\n{\n"appid" "30"\n"name" "Proton 9.0"\n}')
        self.put(f"{base}/config/loginusers.vdf", '"users"\n{\n"76561197960265735"\n{\n"MostRecent" "1"\n}\n}')
        self.put(f"{base}/userdata/8/config/localconfig.vdf", VDF)
        return self.put(f"{base}/userdata/7/config/localconfig.vdf", VDF)

    def test_steam(self):
        conf = self.steam()
        (self.home / ".steam").mkdir()
        (self.home / ".steam/steam").symlink_to(self.home / ".local/share/Steam")
        a, games = self.only("steam")
        self.assertEqual(set(games), {"10", "20"})
        self.assertEqual(games["10"].config, conf)  # the account that logged in last
        o = a.read(games["10"])
        self.assertEqual((o.get("A"), o.wrapper, o.args), ("x y", "gamemoderun", "-novid"))
        bak = self.edit(a, games["10"], [("B", "1")])
        self.assertEqual(bak.read_text(), VDF)
        line = vdfedit.get(vdfedit.parse(conf.read_text()), PATH("10"))
        self.assertEqual(line, 'A="x y" B=1 gamemoderun %command% -novid')
        self.edit(a, games["20"], [("C", "2")])
        self.assertEqual(a.read(games["20"]).get("C"), "2")
        self.assertEqual(a.read(games["10"]).get("B"), "1")

    def test_steam_locked_line_is_raw(self):
        conf = self.steam()
        conf.write_text(vdfedit.set_value(VDF, PATH("10"), "A=1; B=2 %command%"))
        a, games = self.only("steam")
        o = a.read(games["10"])
        self.assertTrue(o.locked)
        self.assertEqual(o.args, "A=1; B=2 %command%")
        self.edit(a, games["10"], args="A=1 B=2 %command%")
        self.assertEqual(a.read(games["10"]).get("B"), "2")

    def test_steam_flatpak(self):
        self.steam(".var/app/com.valvesoftware.Steam/.local/share/Steam")
        a, games = self.only("steam")
        self.assertEqual(games["10"].flavor, "flatpak")

    def lutris(self, conf):
        db = self.home / ".local/share/lutris/pga.db"
        db.parent.mkdir(parents=True)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE games (id INTEGER PRIMARY KEY, name, slug, runner, installed, service, service_id, configpath, directory)")
        con.execute("INSERT INTO games VALUES (1,'Foo','foo','wine',1,'gog','123','foo-1700000000','/g')")
        con.execute("INSERT INTO games VALUES (2,'Bar','bar','wine',0,NULL,NULL,'bar-1','/g')")
        con.commit()
        con.close()
        self.put(f"{conf}/lutris/system.yml", "system:\n  env:\n    GLOBAL: '1'\n")
        return self.put(f"{conf}/lutris/games/foo-1700000000.yml", yaml.safe_dump(
            {"game": {"exe": "/x", "args": "-a"}, "system": {"env": {"N": 1, "S": "x"}, "gamemode": True},
             "wine": {"overrides": {"d3d11": "n,b", "x": "disabled"}, "version": "ge"}}))

    def test_lutris(self):
        for conf in (".local/share", ".config"):  # new and old place of the settings
            with self.subTest(conf):
                import shutil
                shutil.rmtree(self.home / ".local", ignore_errors=True)
                f = self.lutris(conf)
                a, games = self.only("lutris")
                (g,) = games.values()
                self.assertEqual((g.store, g.codename, g.config), ("gog", "123", f))
                o = a.read(g)
                self.assertEqual(lo.parse_dlls(o.get(L.DLL_KEY)), {"d3d11": "n,b", "x": ""})
                self.assertEqual(o.inherited, [("GLOBAL", "1", "Lutris preferences")])
                self.edit(a, g, [("NEW", "a b"), (L.DLL_KEY, "d3d11=n,b;x=;dinput8=n")], wrapper="foo --bar")
                doc = yaml.safe_load(f.read_text())
                self.assertEqual(doc["system"], {"env": {"N": 1, "S": "x", "NEW": "a b"}, "gamemode": True, "prefix_command": "foo --bar"})
                self.assertEqual(doc["wine"], {"overrides": {"d3d11": "n,b", "x": "disabled", "dinput8": "n"}, "version": "ge"})
                self.assertEqual(doc["game"], {"exe": "/x", "args": "-a"})
                self.edit(a, g, [("N", None), ("S", None), ("NEW", None), (L.DLL_KEY, None)])
                doc = yaml.safe_load(f.read_text())
                self.assertNotIn("env", doc["system"])
                self.assertNotIn("overrides", doc["wine"])

    def heroic(self):
        c = ".config/heroic"
        self.put(f"{c}/config.json", {"defaultSettings": {"enviromentOptions": [{"key": "G", "value": "1"}], "wrapperOptions": []}})
        self.put(f"{c}/store_cache/legendary_library.json", {"library": [
            {"app_name": "Catnip", "title": "Borderlands 3", "is_installed": False}, {"app_name": "Z", "title": "Z", "is_installed": False}]})
        self.put(f"{c}/legendaryConfig/legendary/installed.json", {"Catnip": {"title": "Borderlands 3", "install_path": "/g"}})
        self.put(f"{c}/gog_store/installed.json", {"installed": [{"appName": "999"}]})
        self.put(f"{c}/store_cache/gog_library.json", {"games": [{"app_name": "999", "title": "Nine"}]})
        self.put(f"{c}/sideload_apps/library.json", {"games": [{"app_name": "side", "title": "Side"}]})
        return self.home / c / "GamesConfig"

    def test_heroic(self):
        conf = self.heroic()
        a, games = self.only("heroic")
        self.assertEqual({g.key: g.store for g in games.values()}, {"Catnip": "egs", "999": "gog", "side": ""})
        g = games["Catnip"]
        o = a.read(g)
        self.assertEqual(o.get("G"), "1")  # global list, not lost by the first per-game change
        self.assertTrue(o.note)
        self.edit(a, g, [("A", "x y")])
        self.assertEqual(json.loads((conf / "Catnip.json").read_text()), {
            "Catnip": {"enviromentOptions": [{"key": "G", "value": "1"}, {"key": "A", "value": "x y"}]}, "version": "v0", "explicit": True})
        self.put(".config/heroic/GamesConfig/999.json", {"999": {"winePrefix": "/p", "wrapperOptions": [{"exe": "w", "args": "-a 'b c'"}]},
                                                         "version": "v0", "explicit": True})
        g = games["999"]
        self.assertEqual(a.read(g).wrapper, "w -a 'b c'")
        self.edit(a, g, [("A", "1")], args="-x")
        doc = json.loads((conf / "999.json").read_text())["999"]
        self.assertEqual((doc["winePrefix"], doc["launcherArgs"], doc["wrapperOptions"]), ("/p", "-x", [{"exe": "w", "args": "-a 'b c'"}]))
        self.edit(a, g, wrapper="gamescope -f --")
        self.assertEqual(json.loads((conf / "999.json").read_text())["999"]["wrapperOptions"], [{"exe": "gamescope", "args": "-f --"}])

    def faugus(self):
        self.put(".config/faugus-launcher/envar.json", ["RADV_PERFTEST=gpl", "RADV_PERFTEST=bolist"])
        games = [{"gameid": "a", "title": "Gamé A", "launch_arguments": "A=1\ngamemoderun", "game_arguments": "", "playtime": 3, "sdl_enabled": True},
                 {"gameid": "b", "title": "B", "launch_arguments": "", "game_arguments": "-x"}]
        return self.put(".local/share/faugus-launcher/games.json", json.dumps(games, indent=4, ensure_ascii=False))

    def test_faugus(self):
        f = self.faugus()
        before = json.loads(f.read_text())
        a, games = self.only("faugus")
        o = a.read(games["a"])
        self.assertEqual(L.duplicates((k, v) for k, v, _ in o.inherited), [("RADV_PERFTEST", ["gpl", "bolist"])])
        self.edit(a, games["a"], [("B", "x y")])
        before[0]["launch_arguments"] = "A=1\nB='x y'\ngamemoderun"
        self.assertEqual(f.read_text(), json.dumps(before, indent=4, ensure_ascii=False))

    def test_faugus_gameid(self):
        # crc32, as in faugus.core.umu_game_id
        self.assertRegex(L.Faugus.default_gameid("x"), r"^umu-faugus[0-9a-f]{8}$")

    def test_refusals(self):
        f = self.faugus()
        a, games = self.only("faugus")
        g, data = games["a"], f.read_bytes()
        with mock.patch.object(procs, "running", return_value=True), self.assertRaisesRegex(safeio.WriteError, "is running"):
            self.edit(a, g, [("B", "1")])
        for bad in ("A B", "1A", "", "A-B"):
            with self.assertRaises(safeio.WriteError):
                self.edit(a, g, [(bad, "1")])
        with self.assertRaises(safeio.WriteError):
            self.edit(a, g, [("B", "1\n2")])
        with self.assertRaises(safeio.WriteError):
            self.edit(a, g, wrapper="it's broken")
        self.assertEqual(f.read_bytes(), data)
        old = a.read(g)
        f.write_text(f.read_text().replace("A=1", "A=2"))
        with self.assertRaises(safeio.ConflictError):
            a.write(g, old, L.Overrides([EnvVar("A", "3")], old.wrapper, old.args))
        self.assertIn("A=2", f.read_text())
        self.assertEqual(safeio.backups(f), [])

    def test_broken_files_are_never_overwritten(self):
        f = self.faugus()
        a, games = self.only("faugus")
        old = a.read(games["a"])
        f.write_text("{ broken")
        with self.assertRaises(safeio.WriteError):
            a.write(games["a"], old, L.Overrides())
        self.assertEqual(f.read_text(), "{ broken")

    def test_discover_all(self):
        self.steam(), self.lutris(".local/share"), self.heroic(), self.faugus()
        installs, games, problems = L.discover()
        self.assertEqual((len(installs), problems), (4, []))
        self.assertEqual(len({g.uid for g in games}), len(games))


class Processes(unittest.TestCase):
    def test_match(self):
        yes = [("steam", ["/home/u/.local/share/Steam/ubuntu12_32/steam"], "steam"), ("lutris", ["/usr/bin/python3", "/usr/bin/lutris"], "lutris"),
               ("heroic", ["/usr/lib/electron43/electron", "/usr/lib/heroic-games-launcher/app.asar"], "electron"),
               ("heroic", ["/app/bin/heroic/heroic"], "heroic"), ("faugus", ["/usr/bin/python3", "-m", "faugus.tray_only"], "python3"),
               ("faugus", ["/usr/bin/python3", "-m", "faugus.runner", "--game", "x"], "python3")]
        no = [("faugus", ["/usr/bin/python3", "-m", "faugus.backup_daemon", "--daemon"], "python3"), ("steam", ["vim", "steam"], "vim"),
              ("heroic", ["/usr/lib/electron43/electron", "/usr/lib/other/app.asar"], "electron"), ("lutris", ["nano"], "nano")]
        for case in yes:
            self.assertTrue(procs._is(*case), case)
        for case in no:
            self.assertFalse(procs._is(*case), case)


class Umu(unittest.TestCase):
    def test_extract(self):
        got = umu.extract('''"""Game fix for X"""
import os
from protonfixes import util
def main() -> None:
    util.set_environment('A', '1')
    if os.path.exists('x'):
        util.set_environment('B', f'{x}/y')
    util.winedll_override('dinput8', util.OverrideOrder.NATIVE_BUILTIN)
    util.disable_esync()
    util.protontricks('vcrun2022')
    util.del_environment('C')
''')
        self.assertEqual(got["doc"], "Game fix for X")
        self.assertEqual(got["items"], [["env", "A", "1", False], ["env", "B", "‹f'{x}/y'›", True], ["dll", "dinput8", "n,b", False],
                                        ["env", "WINEESYNC", "", False], ["other", "Installs vcrun2022", "", False], ["unset", "C", "", False]])

    def test_tar_symlinks(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for i in range(60):
                d = f"util.set_environment('A', '{i}')".encode()
                m = tarfile.TarInfo(f"r/gamefixes-steam/{i}.py")
                m.size = len(d)
                t.addfile(m, io.BytesIO(d))
            m = tarfile.TarInfo("r/gamefixes-egs/umu-7.py")
            m.type, m.linkname = tarfile.SYMTYPE, "../gamefixes-steam/7.py"
            t.addfile(m)
        fixes = umu._read_tar(buf.getvalue())
        self.assertEqual(fixes["egs/umu-7"]["items"], [["env", "A", "7", False]])

    def test_database(self):
        db = umu.Database([["Borderlands 3", "egs", "Catnip", "umu-397540"], ["Twice", "gog", "1", "umu-1"], ["Twice", "egs", "2", "umu-2"]])
        self.assertEqual(db.lookup("egs", "catnip", "")[0], "umu-397540")
        self.assertEqual(db.lookup("", "", "Borderlands® III")[0], "umu-397540")
        self.assertEqual(db.lookup("", "", "Twice"), ("", ""))  # ambiguous: no guess

    def test_report(self):
        fix = {"doc": "d", "items": [["env", "A", "1", False]]}
        fixes = {"umu/umu-5": fix, "steam/6": fix}
        proton = umu.ProtonInfo({"7": ["noopwr"]}, {})
        g = L.Game("faugus", "native", "k", "T", Path("x"), appid="5", umu_id="umu-5")
        r = umu.report(g, L.Overrides(), fixes, proton)
        self.assertEqual((r.applied, r.set_gameid), (False, "umu-5"))
        self.assertTrue(umu.report(g, L.Overrides([EnvVar("GAMEID", "umu-5")]), fixes, proton).applied)
        g.appid, g.umu_id = "6", "umu-6"
        r = umu.report(g, L.Overrides(), fixes, proton)
        self.assertEqual((r.script, r.applied, r.set_gameid), ("steam/6", False, ""))
        g.appid, g.umu_id = "7", "umu-7"
        self.assertEqual(umu.report(g, L.Overrides(), fixes, proton).set_gameid, "umu-7")
        s = L.Game("steam", "native", "6", "T", Path("x"), "steam", "6", "6", "umu-6", runner="GE-Proton10")
        self.assertTrue(umu.report(s, L.Overrides(), fixes, proton).applied)
        s.runner = "proton_experimental"
        self.assertFalse(umu.report(s, L.Overrides(), fixes, proton).applied)

    def test_parse_proton(self):
        flags, names = umu.parse_proton('''
def default_compat_config():
    ret = set()
    if "SteamAppId" in os.environ:
        appid = 1
        if appid in ["10", "20"]:
            ret.add("noopwr")
class S:
    def x(self):
        self.check_environment("PROTON_NO_ESYNC", "noesync")
''')
        self.assertEqual((flags, names), ({"10": ["noopwr"], "20": ["noopwr"]}, {"noesync": "PROTON_NO_ESYNC"}))


class Community(unittest.TestCase):
    def test_lutris(self):
        (s,) = community.parse_lutris({"slug": "x", "installers": [{"version": "GOG", "script": {
            "system": {"env": {"DXVK_HUD": 1, "LD_PRELOAD": "evil.so", "P": "$GAMEDIR/x"}}, "wine": {"overrides": {"d3d11": "native,builtin", "q": "bogus"}}}},
            {"version": "none", "script": {}}, {"script": None}]})
        self.assertEqual((s.env, s.dlls), ({"DXVK_HUD": "1"}, {"d3d11": "n,b"}))
        self.assertEqual(set(s.skipped), {"LD_PRELOAD", "P"})
        self.assertEqual(community.parse_lutris(None), [])

    def test_exact_match(self):
        hits = [("1", "Red Dead Redemption 2"), ("2", "Red Dead Redemption")]
        self.assertEqual(community.exact_match("Red Dead Redemption", hits), "2")
        self.assertEqual(community.exact_match("Red Dead", hits), "")

    def test_cache_survives_offline(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_CACHE_HOME": d}):
            with mock.patch.object(net, "download", return_value=b'{"a": 1}'):
                self.assertEqual(net.cached("x.json", "u", 100)[0], {"a": 1})
            with mock.patch.object(net, "download", side_effect=OSError("offline")):
                self.assertEqual(net.cached("x.json", "u", 0)[0::2], ({"a": 1}, "offline"))
                self.assertEqual(net.cached("y.json", "u", 0), (None, None, "offline"))


class Catalog(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(len(catalog.BY_KEY), len(catalog.CATALOG))
        for v in catalog.CATALOG:
            self.assertRegex(v.key, lo.NAME)

    def test_choice_is_saved(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d}):
            g = L.Game("faugus", "native", "k", "T", Path("x"))
            settings.set_appid(g.uid, "42")
            settings.resolve(g, umu.Database([]))
            self.assertEqual((g.appid, g.umu_id), ("42", "umu-42"))


if __name__ == "__main__":
    unittest.main()
