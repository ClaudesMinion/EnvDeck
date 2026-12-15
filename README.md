# EnvDeck

See and change the environment variables, wrapper command and arguments of every game you have in **Steam**,
**Lutris**, **Heroic** and **Faugus**, in one window. Changes are saved in each launcher's own settings.

![A Steam game's variables, automatic fixes and rating](docs/editor.png)

**AppImage** (no Python or Qt needed): download `EnvDeck-<version>-x86_64.AppImage` from the
[Releases page](https://github.com/ClaudesMinion/EnvDeck/releases), then

    chmod +x EnvDeck-*-x86_64.AppImage
    ./EnvDeck-*-x86_64.AppImage

**From source** (needs Python 3.10+, PySide6 and PyYAML):

    ./install.sh             # per user: ~/.local/bin/envdeck + menu entry
    python3 -m envdeck       # or run it from this folder

## What a game shows

- **Your variables**: what is set for this game now. Edit, then **Apply** (Ctrl+S). *Add variable* offers common
  ones with explanations. Variables that come from the launcher's global settings are listed below the editor.
- **Automatic fixes**: what the game's [umu-protonfixes](https://github.com/Open-Wine-Components/umu-protonfixes)
  script and Proton's built-in list do, and whether they run with the current setup.
- **Community**: variables from Lutris install scripts (one click to add) and the ProtonDB rating.

| A fix that Faugus doesn't trigger | Heroic's global variables |
|---|---|
| ![Fix card offering to set GAMEID](docs/fixes.png) | ![Heroic game](docs/heroic.png) |

## Safety

- Nothing is written while the launcher is running, because it would overwrite the change when it exits.
- Every change first makes a backup next to the file (`games.json.20261214-213000.bak`). **Backups** brings back one
  game's settings. The very first backup and the 20 newest are kept.
- Files are replaced atomically, and only if they haven't changed since the game was opened. The new content is read
  back and compared before it is saved. Steam's `localconfig.vdf` is edited in place: one line changes.
- Fix scripts are parsed, never run. Suggestions that could load code or move the prefix are shown but not added.

## Where settings live

Flatpak versions are looked for under `~/.var/app/<id>/`, Steam's snap under `~/snap/steam/common`.

| Launcher | Games | Per-game settings |
|---|---|---|
| Steam | `steamapps/appmanifest_*.acf` in every library | `userdata/<id>/config/localconfig.vdf`, `LaunchOptions` (the account used last) |
| Lutris | `~/.local/share/lutris/pga.db` | `games/<configpath>.yml` in `~/.config/lutris`, or `~/.local/share/lutris` on newer installs: `system.env`, `wine.overrides`, `system.prefix_command`, `game.args` |
| Heroic | `store_cache/`, the stores' `installed.json`, `sideload_apps/` | `GamesConfig/<app>.json`: `enviromentOptions`, `wrapperOptions`, `launcherArgs` |
| Faugus | `~/.local/share/faugus-launcher/games.json` | the same file: `launch_arguments`, `game_arguments` |

## Good to know

- **Heroic**: a game's own variable list replaces the global list. The first change therefore copies the global ones.
- **Lutris**: `WINEDLLOVERRIDES` is saved as Wine DLL overrides, because Lutris overwrites the plain variable.
- **Faugus** starts each game with a made-up ID (`umu-faugus…`), so umu-protonfixes never match. If there is a fix,
  EnvDeck offers to set `GAMEID`.
- umu reads `GAMEID`; setting `UMU_ID` for `umu-run` does nothing.
- **ProtonDB** only publishes ratings. Players' launch options are on its web pages, so there is a link instead.
- Steam launch options that are really shell scripts (`a; b && %command%`) are edited as one line of text.

## Tested with

Version 0.1.0, on CachyOS with Steam, Faugus 2.6.4, Heroic 2.22.4 and Lutris 0.5.23 as Arch packages. Saving was checked
on copies of real Steam and Faugus settings. Lutris and Heroic saving follows those versions' source code and was tested
with sample files only. Flatpak and Snap paths are supported but have not been tried with real installs.

## Network and files

It downloads the umu database and fixes from GitHub (every 3 days), and looks up the game you open on Steam's search
(title), ProtonDB (AppID) and Lutris (title). Answers are cached in `~/.cache/envdeck`, so it works offline. AppIDs you
pick by hand are in `~/.config/envdeck/config.json`.

## Development

    python3 -m unittest discover -s tests
    packaging/build-appimage.sh      # dist/EnvDeck-<version>-x86_64.AppImage

`envdeck/launchers.py` holds the four adapters; `safeio.py`, `vdfedit.py` and `launchopts.py` do the careful parts.
Only `app.py` uses Qt.

License: GPL-3.0.
