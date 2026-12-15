"""Valve KeyValues text: read it, and change one value while leaving every other byte alone.

Rewriting localconfig.vdf through a parser reorders and re-escapes things, so edits are done in place.
"""
import re

_TOKEN = re.compile(r'\s+|//[^\n]*|\[[^\]\n]*\]|"(?:[^"\\]|\\.)*"|[{}]|[^\s{}"]+', re.S)
_UNESCAPE = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


class VdfError(ValueError):
    pass


def unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: _UNESCAPE.get(m[1], m[0]), s, flags=re.S)


def escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


class Node:
    """One `"key" value` pair. `value` is a string, or a list of Nodes for a block."""
    __slots__ = ("key", "value", "start", "end", "close")

    def __init__(self, key, value, start, end, close=None):
        self.key, self.value, self.start, self.end, self.close = key, value, start, end, close


def parse(text: str) -> list[Node]:
    tokens, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise VdfError(f"unexpected character at offset {pos}")
        t = m[0]
        if not (t.isspace() or t.startswith("//") or t.startswith("[") or t == "\ufeff"):
            tokens.append((t, m.start(), m.end()))
        pos = m.end()

    def text_of(t):
        return unescape(t[1:-1]) if t.startswith('"') else t

    root: list[Node] = []
    stack = [(root, None)]
    i = 0
    while i < len(tokens):
        t, s, e = tokens[i]
        if t == "}":
            if len(stack) == 1:
                raise VdfError("unexpected }")
            _, node = stack.pop()
            node.close, node.end = s, e
            i += 1
            continue
        if t == "{" or i + 1 >= len(tokens) or tokens[i + 1][0] == "}":
            raise VdfError(f"key without a value at offset {s}")
        v, _, ve = tokens[i + 1]
        if v == "{":
            node = Node(text_of(t), [], s, ve)
            stack[-1][0].append(node)
            stack.append((node.value, node))
        else:
            stack[-1][0].append(Node(text_of(t), text_of(v), s, ve))
        i += 2
    if len(stack) != 1:
        raise VdfError("missing }")
    return root


def child(nodes: list[Node], key: str) -> Node | None:
    """Steam is not consistent about case ("apps" / "Apps")."""
    return next((n for n in nodes if n.key.lower() == key.lower()), None)


def find(nodes: list[Node], path) -> Node | None:
    node = None
    for key in path:
        if not isinstance(nodes, list):
            return None
        node = child(nodes, key)
        if node is None:
            return None
        nodes = node.value
    return node


def get(nodes: list[Node], path, default=None):
    node = find(nodes, path)
    return node.value if node and isinstance(node.value, str) else default


def plain(nodes: list[Node]) -> list:
    return [(n.key, plain(n.value) if isinstance(n.value, list) else n.value) for n in nodes]


def _without(nodes: list[Node], path) -> list:
    """Everything except the value at `path` (and blocks that are empty without it)."""
    out = []
    for n in nodes:
        if path and n.key.lower() == path[0].lower():
            if len(path) == 1:
                continue
            if isinstance(n.value, list):
                rest = _without(n.value, path[1:])
                if rest:
                    out.append((n.key, rest))
                continue
        out.append((n.key, plain(n.value) if isinstance(n.value, list) else n.value))
    return out


def set_value(text: str, path, value: str) -> str:
    """Return text with the string at path set. An empty value removes the line."""
    nodes = parse(text)
    node = find(nodes, path)
    nl = "\r\n" if "\r\n" in text else "\n"
    if node is not None:
        if isinstance(node.value, list):
            raise VdfError(f"{path[-1]} is a block")
        if value:
            # keep the key and the whitespace after it
            key_end = _TOKEN.match(text, node.start).end()
            gap = re.match(r"\s*", text[key_end:])[0]
            new = text[:key_end] + gap + f'"{escape(value)}"' + text[node.end:]
        else:
            s = text.rfind("\n", 0, node.start) + 1
            e = text.find("\n", node.end)
            e = len(text) if e < 0 else e + 1
            if text[s:node.start].strip() or text[node.end:e].strip():
                s, e = node.start, node.end  # something else shares the line
            new = text[:s] + text[e:]
    elif not value:
        return text
    else:
        depth, block = 0, None
        while depth < len(path) - 1:
            nxt = find(nodes, path[:depth + 1])
            if nxt is None or not isinstance(nxt.value, list):
                break
            block, depth = nxt, depth + 1
        if block is None:
            raise VdfError(f"no {path[0]} block")
        lines = []
        for d in range(depth, len(path) - 1):
            lines += ["\t" * d + f'"{escape(path[d])}"', "\t" * d + "{"]
        lines.append("\t" * (len(path) - 1) + f'"{escape(path[-1])}"\t\t"{escape(value)}"')
        for d in range(len(path) - 2, depth - 1, -1):
            lines.append("\t" * d + "}")
        at = text.rfind("\n", 0, block.close) + 1
        lead = ""
        if text[at:block.close].strip():  # "{ }" on one line
            at, lead = block.close, nl
        new = text[:at] + lead + nl.join(lines) + nl + text[at:]
    after = parse(new)
    if get(after, path, "") != value or _without(after, path) != _without(nodes, path):
        raise VdfError("the edit would have changed something else; nothing was written")
    return new
