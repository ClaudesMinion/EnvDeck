"""Variables offered in the Add menu. Anything else can be typed in."""
from dataclasses import dataclass

ON = ("1", "0")


@dataclass(frozen=True)
class Var:
    key: str
    group: str
    help: str
    choices: tuple[str, ...] = ()
    default: str = "1"
    many: bool = False  # comma-separated list


_P, _W, _D, _G, _O, _I = ("Proton", "Wine", "DXVK / VKD3D", "GPU and drivers", "Overlays and compositor", "Game identity (umu)")

CATALOG = [
    Var("PROTON_ENABLE_WAYLAND", _P, "Use Wine's native Wayland driver instead of XWayland.", ON),
    Var("PROTON_ENABLE_HDR", _P, "Enable HDR output (GE-Proton; needs the Wayland driver or gamescope).", ON),
    Var("PROTON_USE_WINED3D", _P, "Use OpenGL-based WineD3D instead of DXVK. Slow, for troubleshooting.", ON),
    Var("PROTON_USE_WOW64", _P, "Run 32-bit games without 32-bit libraries.", ON),
    Var("PROTON_NO_ESYNC", _P, "Turn off eventfd synchronisation. Newer builds prefer NTSync anyway.", ON),
    Var("PROTON_NO_FSYNC", _P, "Turn off futex synchronisation.", ON),
    Var("PROTON_NO_NTSYNC", _P, "Turn off NTSync kernel synchronisation.", ON),
    Var("PROTON_FSR4_UPGRADE", _P, "Replace the game's FSR 3.1 DLL with FSR 4 (GE-Proton, Proton-CachyOS).", ON),
    Var("PROTON_DLSS_UPGRADE", _P, "Use the newest DLSS DLLs (GE-Proton, Proton-CachyOS).", ON),
    Var("PROTON_XESS_UPGRADE", _P, "Use the newest XeSS DLLs (GE-Proton, Proton-CachyOS).", ON),
    Var("PROTON_ENABLE_NVAPI", _P, "Expose NVAPI (DLSS, Reflex) on NVIDIA. Older builds; on by default in recent ones.", ON),
    Var("PROTON_FORCE_NVAPI", _P, "Expose NVAPI even where Proton turns it off for a game.", ON),
    Var("PROTON_DISABLE_NVAPI", _P, "Hide NVAPI from the game.", ON),
    Var("PROTON_HIDE_NVIDIA_GPU", _P, "Report an AMD GPU instead of an NVIDIA one.", ON),
    Var("PROTON_HIDE_APU", _P, "Report an integrated AMD GPU as a dedicated one.", ON),
    Var("PROTON_PREFER_SDL", _P, "Use SDL for controllers instead of hidraw.", ON),
    Var("PROTON_HEAP_DELAY_FREE", _P, "Delay freeing memory; works around use-after-free crashes.", ON),
    Var("PROTON_LOG", _P, "Write a debug log (steam-<appid>.log in your home folder).", ON),
    Var("WINEDLLOVERRIDES", _W, "Pick native or built-in DLLs, e.g. dinput8=n,b;winmm=n,b. Needed by most mod loaders.", (),
        "dinput8=n,b"),
    Var("WINEDEBUG", _W, "Wine debug channels. -all silences them.", ("-all", "+fixme", "+loaddll", "+relay"), "-all"),
    Var("WINEPREFIX", _W, "Folder of the Wine prefix. Launchers set this themselves; change it only if you must.", (), ""),
    Var("WINE_FULLSCREEN_FSR", _W, "Upscale fullscreen games with FSR 1 (GE-Proton).", ON),
    Var("DXVK_HUD", _D, "DXVK's own overlay.", ("fps", "fps,frametimes", "compiler", "full", "1"), "fps"),
    Var("DXVK_FRAME_RATE", _D, "Limit frames per second (Direct3D 8 to 11).", ("30", "40", "60", "90", "120", "0"), "60"),
    Var("DXVK_STATE_CACHE", _D, "0 turns the pipeline cache off. Removed in newer DXVK versions.", ("0", "1"), "0"),
    Var("DXVK_FILTER_DEVICE_NAME", _D, "Only use the Vulkan device whose name contains this text.", (), ""),
    Var("VKD3D_CONFIG", _D, "VKD3D-Proton options for Direct3D 12.", ("dxr", "dxr11", "nodxr", "no_upload_hvv", "force_static_cbv"),
        "dxr", True),
    Var("VKD3D_FEATURE_LEVEL", _D, "Feature level reported to Direct3D 12 games.", ("12_0", "12_1", "12_2"), "12_2"),
    Var("VKD3D_FRAME_RATE", _D, "Limit frames per second (Direct3D 12).", ("30", "40", "60", "90", "120", "0"), "60"),
    Var("RADV_PERFTEST", _G, "Optional features of the AMD Vulkan driver, comma separated.", ("gpl", "rtwave64", "bolist", "nggc", "sam"),
        "gpl", True),
    Var("RADV_DEBUG", _G, "Debug switches of the AMD Vulkan driver, comma separated.", ("nodcc", "nohiz", "llvm", "zerovram"), "nodcc", True),
    Var("MESA_VK_DEVICE_SELECT", _G, "Pick the Vulkan GPU by vendor:device ID; “list” prints them.", ("list",), "list"),
    Var("DRI_PRIME", _G, "Pick the Mesa GPU: 1 is the dedicated one.", ("1", "0"), "1"),
    Var("mesa_glthread", _G, "Run OpenGL calls on a second thread.", ("true", "false"), "true"),
    Var("__NV_PRIME_RENDER_OFFLOAD", _G, "Render on the NVIDIA GPU of a hybrid laptop.", ON),
    Var("__GLX_VENDOR_LIBRARY_NAME", _G, "OpenGL driver to load.", ("nvidia", "mesa"), "nvidia"),
    Var("PROTON_ENABLE_NGX_UPDATER", _G, "Let NVIDIA NGX download newer DLSS models.", ON),
    Var("MANGOHUD", _O, "Show MangoHud.", ON),
    Var("MANGOHUD_CONFIG", _O, "MangoHud options, comma separated.", ("fps_only", "full", "fps_limit=60", "no_display"), "fps_only", True),
    Var("ENABLE_GAMESCOPE_WSI", _O, "Gamescope's Vulkan layer, for HDR and frame limiting inside gamescope.", ON),
    Var("ENABLE_VKBASALT", _O, "Post-processing with vkBasalt.", ON),
    Var("GAMEID", _I, "Game ID for umu, e.g. umu-1245620. Decides which umu-protonfixes run.", (), "umu-"),
    Var("STORE", _I, "Store the game came from; picks the store's own fixes.",
        ("none", "egs", "gog", "amazon", "humble", "itchio", "ubisoft", "ea", "battlenet", "zoomplatform"), "none"),
]
BY_KEY = {v.key: v for v in CATALOG}
GROUPS = list(dict.fromkeys(v.group for v in CATALOG))


def for_launcher(launcher: str) -> list[Var]:
    # Steam's own games don't go through umu-run
    return [v for v in CATALOG if not (launcher == "steam" and v.group == _I)]


def hint(key: str, value: str, launcher: str, known_proton: set[str]) -> str:
    """A problem worth pointing out, or an empty string."""
    v = BY_KEY.get(key)
    if key == "UMU_ID":
        return "umu-run reads GAMEID, not UMU_ID."
    if launcher == "steam" and key == "GAMEID":
        return "Steam doesn't start games through umu-run, so this has no effect."
    if key == "GAMEID" and not value.startswith("umu-"):
        return "umu IDs start with “umu-”."
    if known_proton and key.startswith("PROTON_") and key not in known_proton:
        return "None of the Proton builds installed here mention this variable."
    if v and not value and v.default:
        return "Empty value."
    if v and v.choices == ON and value not in ON:
        return "Expected 1 or 0."
    if v and v.key == "VKD3D_FEATURE_LEVEL" and value not in v.choices:
        return "Expected one of " + ", ".join(v.choices) + "."
    return ""
