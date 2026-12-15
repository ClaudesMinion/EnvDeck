"""Take launch strings apart and put them back without disturbing what wasn't edited.

Steam:   KEY=VAL ... wrapper --opts -- %command% game args      (run by a shell)
Faugus:  one entry per line, KEY=VAL or a wrapper command, no %command%  (split with shlex)
"""
import re
import shlex
from dataclasses import dataclass, field

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")
_SAFE = re.compile(r"[\w@%+=:,./~\-]*\Z", re.ASCII)
COMMAND = "%command%"


class ParseError(ValueError):
    pass


@dataclass
class EnvVar:
    key: str
    value: str
    raw: str = field(default="", compare=False)  # original spelling, reused while key and value are unchanged

    def text(self) -> str:
        return self.raw or f"{self.key}={quote(self.value)}"


def quote(value: str) -> str:
    """Quote for a shell, leaving $VARS working."""
    if _SAFE.match(value):
        return value
    if "$" in value:
        return '"' + re.sub(r'([\\"`])', r"\\\1", value) + '"'
    return shlex.quote(value)


def _word(text: str, pos: int) -> tuple[int, int, bool]:
    """Next word as (start, end, has_shell_operator). start == end at the end of the text."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    start, quote_char, operator = pos, "", False
    while pos < n:
        c = text[pos]
        if quote_char:
            if c == "\\" and quote_char == '"':
                pos += 1
            elif c == quote_char:
                quote_char = ""
            elif c == "`" and quote_char == '"' or text.startswith("$(", pos) and quote_char == '"':
                operator = True
        elif c in "'\"":
            quote_char = c
        elif c == "\\":
            pos += 1
        elif c.isspace():
            break
        elif c in ";&|()<>`":
            operator = True
        pos += 1
    if quote_char or pos > n:
        raise ParseError("unbalanced quotes")
    return start, pos, operator


def _value(raw: str) -> str:
    parts = shlex.split(raw)
    return parts[0].split("=", 1)[1]


@dataclass
class LaunchOptions:
    env: list[EnvVar] = field(default_factory=list)
    wrapper: str = ""
    args: str = ""
    has_command: bool = False
    complex: bool = False  # shell script-like: only safe to edit as raw text
    via_env: bool = False  # started with the `env` command


def parse_steam(text: str) -> LaunchOptions:
    if COMMAND not in text:
        # Steam appends all of it to the game's command line, even things that look like VAR=1
        return LaunchOptions(args=text.strip())
    out = LaunchOptions(has_command=True)
    pos = 0
    try:
        s, e, _ = _word(text, 0)
        if text[s:e] == "env":
            s2, e2, _ = _word(text, e)
            if _ASSIGN.match(text[s2:e2]):
                out.via_env, pos = True, e
        while True:
            s, e, operator = _word(text, pos)
            raw = text[s:e]
            if s == e or operator or not _ASSIGN.match(raw) or COMMAND in raw:
                break
            out.env.append(EnvVar(raw.split("=", 1)[0], _value(raw), raw))
            pos = e
    except (ParseError, ValueError):
        out.complex = True
    before, _, after = text[pos:].partition(COMMAND)
    out.wrapper, out.args = before.strip(), after.strip()
    if after and not after[0].isspace() or before and not before[-1].isspace():
        out.complex = True  # "%command%" glued to or quoted with something else
    p = 0
    try:
        while True:
            s, e, operator = _word(before, p)
            if s == e:
                break
            out.complex |= operator
            p = e
    except ParseError:
        out.complex = True
    return out


def render_steam(o: LaunchOptions) -> str:
    if not (o.env or o.wrapper):
        if not o.args:
            return ""
        return f"{COMMAND} {o.args}" if o.has_command else o.args
    parts = (["env"] if o.via_env and o.env else []) + [v.text() for v in o.env]
    return " ".join(p for p in (*parts, o.wrapper, COMMAND, o.args) if p)


def parse_faugus(text: str) -> LaunchOptions:
    """Faugus turns every KEY=VAL word into a variable, wherever it stands."""
    out = LaunchOptions()
    rest, pos, gap_start = [], 0, 0
    try:
        while True:
            s, e, _ = _word(text, pos)
            if s == e:
                break
            raw = text[s:e]
            if _ASSIGN.match(raw):
                out.env.append(EnvVar(raw.split("=", 1)[0], _value(raw), raw))
            else:
                rest.append((text[gap_start:s] if rest else "", raw))
            pos = gap_start = e
    except (ParseError, ValueError):
        return LaunchOptions(wrapper=text, complex=True)
    # Wrapper words keep their own lines; a variable between two of them becomes a space
    out.wrapper = "".join((("\n" if "\n" in gap else " ") if i else "") + raw for i, (gap, raw) in enumerate(rest))
    return out


def render_faugus(o: LaunchOptions) -> str:
    return "\n".join([v.text() for v in o.env] + ([o.wrapper] if o.wrapper.strip() else []))


# --- WINEDLLOVERRIDES -------------------------------------------------------

def parse_dlls(text: str) -> dict[str, str]:
    """"d3d11,dxgi=n;x=" -> {"d3d11": "n", "dxgi": "n", "x": ""}"""
    out = {}
    for part in text.split(";"):
        names, sep, how = part.partition("=")
        if not sep:
            continue
        for name in names.split(","):
            if name.strip():
                out[name.strip()] = how.strip().replace(" ", "")
    return out


def render_dlls(dlls: dict[str, str]) -> str:
    groups: dict[str, list[str]] = {}
    for name, how in dlls.items():
        groups.setdefault(how, []).append(name)
    return ";".join(f"{','.join(names)}={how}" for how, names in groups.items())


def merge_dlls(text: str, extra: dict[str, str]) -> str:
    """Add overrides to a WINEDLLOVERRIDES value; only dlls named in `extra` change."""
    have = parse_dlls(text)
    if all(have.get(k) == v for k, v in extra.items()):
        return text
    return render_dlls({**have, **extra})
