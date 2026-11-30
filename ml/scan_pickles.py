"""Static safety scan of pickle files — never unpickles anything.

Walks each file's opcode stream with pickletools and collects every global the pickle
would import (GLOBAL / STACK_GLOBAL / INST). Exits non-zero if any import falls outside
an allowlist of scikit-learn / NumPy / stdlib-builtin modules.

Usage: python -I ml/scan_pickles.py <file.pkl> [...]
"""

from __future__ import annotations

import pickletools
import sys

ALLOWED_PREFIXES = (
    "sklearn.",
    "numpy",            # numpy, numpy.core.multiarray, numpy._core...
    "builtins.",        # only specific harmless names below
    "_codecs.encode",   # numpy uses it to restore raw byte buffers
    "collections.OrderedDict",
    "copyreg._reconstructor",
    "scipy.sparse.",
)
BLOCKED_BUILTINS = {"eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "globals", "input"}


STRING_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "UNICODE", "BINUNICODE8"}
GET_OPS = {"GET", "BINGET", "LONG_BINGET"}
PUT_OPS = {"PUT", "BINPUT", "LONG_BINPUT"}


def globals_in(path: str) -> set[str]:
    """Collect imported globals, resolving STACK_GLOBAL operands through the memo table."""
    found: set[str] = set()
    pushed: list[str | None] = []  # value of each push (None = not a string we track)
    memo: dict[int, str | None] = {}
    with open(path, "rb") as f:
        for op, arg, _pos in pickletools.genops(f):
            name = op.name
            if name in STRING_OPS:
                pushed.append(arg)
            elif name in GET_OPS:
                pushed.append(memo.get(arg))
            elif name == "MEMOIZE":
                memo[len(memo)] = pushed[-1] if pushed else None
            elif name in PUT_OPS:
                memo[arg] = pushed[-1] if pushed else None
            elif name in ("GLOBAL", "INST"):
                found.add(arg.replace(" ", "."))
                pushed.append(None)
            elif name == "STACK_GLOBAL":
                mod, attr = (pushed[-2], pushed[-1]) if len(pushed) >= 2 else (None, None)
                found.add(f"{mod}.{attr}" if mod and attr else "<unresolved STACK_GLOBAL>")
                pushed.append(None)
            elif op.stack_after:  # any other push: track position so pairs stay aligned
                pushed.append(None)
    return found


def ok(name: str) -> bool:
    if name.startswith("builtins."):
        return name.split(".", 1)[1] not in BLOCKED_BUILTINS
    return name.startswith(ALLOWED_PREFIXES)


def main(paths: list[str]) -> int:
    bad = 0
    for p in paths:
        gl = sorted(globals_in(p))
        flagged = [g for g in gl if not ok(g)]
        status = "SAFE" if not flagged else "REJECT"
        print(f"[{status}] {p}")
        for g in gl:
            print(f"    {'!!' if g in flagged else '  '} {g}")
        bad += bool(flagged)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
