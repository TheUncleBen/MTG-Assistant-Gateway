from __future__ import annotations

import base64
import hashlib
import json
import lzma
import os
import re
import sys
import types
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REACH = Path(__file__).with_name("test_reach.xz")
TOOL = 4
WIDTH = 4000
LINE = re.compile(r"reach (\d+)/(\d+) ([0-9a-f]{8}) ([A-Za-z0-9+/=]+)\s*$")
HIDDEN = re.compile(
    r"(^|/)(\.git|__pycache__|node_modules|\.pytest_cache|\.ruff_cache)(/|$)|\.pyc$|\.egg-info"
)
REWRITE = f"{os.sep}_pytest{os.sep}assertion{os.sep}"
Record = dict[str, set[str]]


def wanted() -> bool:
    return os.environ.get("MTG_RECORD_REACH") == "1" and hasattr(sys, "monitoring")


def plain(qualname: str) -> str:
    return re.sub(r"(\.<locals>)?\.<(lambda|listcomp|genexpr|dictcomp|setcomp)>.*$", "", qualname)


class Recorder:
    def __init__(self, root: Path = ROOT) -> None:
        self.root = f"{root}{os.sep}"
        self.seen: dict[str, Record] = defaultdict(lambda: defaultdict(set))
        self.now: str | None = None
        self.importing = True
        self.names: dict[types.CodeType, tuple[str, str] | None] = {}
        self.empty: list[Any] | None = None
        self.cached: list[Any] = []

    def inside(self, path: object) -> str | None:
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if isinstance(path, os.PathLike):
            path = os.fspath(path)
        if not isinstance(path, str) or path.startswith("<"):
            return None
        full = os.path.abspath(path)
        if not full.startswith(self.root):
            return None
        rel = full[len(self.root) :]
        return None if HIDDEN.search(rel) else rel

    def owner(self) -> str | None:
        if not self.importing:
            return self.now
        frame = sys._getframe(2)
        while frame is not None:
            if frame.f_code.co_name == "<module>":
                rel = self.inside(frame.f_code.co_filename)
                if rel:
                    return f"import {rel}"
            frame = frame.f_back
        return self.now

    def numbering(self) -> bool:
        frame = sys._getframe(2)
        for _ in range(8):
            if frame is None:
                break
            code = frame.f_code
            if code.co_name in ("static_version", "_asset_version") and code.co_filename.startswith(
                self.root
            ):
                return True
            frame = frame.f_back
        return False

    def starting(self) -> bool:
        if self.importing:
            return False
        frame = sys._getframe(2)
        while frame is not None:
            code = frame.f_code
            if code.co_name == "create_app" and code.co_filename.startswith(self.root):
                return True
            frame = frame.f_back
        return False

    def started(self, code: types.CodeType, _offset: int) -> Any:
        if code not in self.names:
            rel = self.inside(code.co_filename)
            self.names[code] = (rel, plain(code.co_qualname)) if rel else None
        name = self.names[code]
        if name is None:
            return sys.monitoring.DISABLE
        if name[1] == "<module>":
            return None
        who = self.owner()
        if who:
            self.seen[who]["ran"].add(f"{name[0]}:{name[1]}")
        return None if self.importing else sys.monitoring.DISABLE

    def audit(self, event: str, args: tuple[Any, ...]) -> None:
        if event == "open":
            if isinstance(args[1], str) and set(args[1]) & set("wax+"):
                return
            caller = sys._getframe(1).f_code.co_filename
            if caller.startswith("<frozen importlib") or REWRITE in caller:
                return
            if self.numbering():
                return
            self.note("startup" if self.starting() else "read", args[0])
        elif event in ("os.listdir", "os.scandir"):
            self.note("listed", args[0] if args[0] is not None else ".")
        elif event == "subprocess.Popen" and self.now:
            words = [args[0], *args[1]] if not isinstance(args[1], str) else [args[0], args[1]]
            line = " ".join(os.fsdecode(w) if isinstance(w, bytes) else str(w) for w in words)
            if "playwright" not in line and "ms-playwright" not in line and "pw-browsers" not in line:
                self.seen[self.now]["started"].add(Path(str(words[0])).name)

    def note(self, kind: str, path: object) -> None:
        if isinstance(path, int):
            return
        rel = self.inside(path)
        who = self.owner() if rel else None
        if rel and who:
            self.seen[who][kind].add(rel)

    def begin(self, test_file: str) -> None:
        self.now, self.importing = test_file, False
        if self.empty is None:
            self.empty = []
            for name, mod in list(sys.modules.items()):
                if name.startswith("mtg_gateway"):
                    for value in list(vars(mod).values()):
                        if isinstance(value, dict) and not value:
                            self.empty.append(value)
                        elif hasattr(value, "cache_clear") and value not in self.cached:
                            self.cached.append(value)
        for value in self.empty:
            value.clear()
        for value in self.cached:
            value.cache_clear()
        sys.monitoring.restart_events()

    def collecting(self, test_file: str | None) -> None:
        self.now, self.importing = test_file, True
        sys.monitoring.restart_events()

    def start(self) -> None:
        mon = sys.monitoring
        mon.use_tool_id(TOOL, "mtg-reach")
        mon.register_callback(TOOL, mon.events.PY_START, self.started)
        mon.set_events(TOOL, mon.events.PY_START)
        sys.addaudithook(self.audit)

    def data(self) -> dict[str, dict[str, list[str]]]:
        return {who: {k: sorted(v) for k, v in kinds.items()} for who, kinds in list(self.seen.items())}


def merge(parts: Iterable[dict[str, dict[str, list[str]]]]) -> dict[str, dict[str, list[str]]]:
    out: dict[str, Record] = defaultdict(lambda: defaultdict(set))
    for part in parts:
        for who, kinds in part.items():
            for kind, names in kinds.items():
                out[who][kind] |= set(names)
    return {who: {k: sorted(v) for k, v in sorted(kinds.items())} for who, kinds in sorted(out.items())}


def pack(data: dict[str, dict[str, list[str]]]) -> bytes:
    names = sorted({n for kinds in data.values() for found in kinds.values() for n in found})
    at = {n: i for i, n in enumerate(names)}
    small = {who: {k: [at[n] for n in v] for k, v in kinds.items()} for who, kinds in data.items()}
    text = json.dumps({"names": names, "seen": small}, separators=(",", ":"), sort_keys=True)
    return lzma.compress(text.encode(), preset=9)


def unpack(raw: bytes) -> dict[str, dict[str, list[str]]]:
    got = json.loads(lzma.decompress(raw))
    names = got["names"]
    return {who: {k: [names[i] for i in v] for k, v in kinds.items()} for who, kinds in got["seen"].items()}


def pack_with_key(parts: list[dict[str, dict[str, list[str]]]]) -> tuple[bytes, str]:
    raw = pack(merge(parts))
    return raw, hashlib.sha256(raw).hexdigest()[:8]


def lines(raw: bytes, key: str) -> Iterator[str]:
    text = base64.b64encode(raw).decode()
    pieces = [text[i : i + WIDTH] for i in range(0, len(text), WIDTH)]
    for n, piece in enumerate(pieces, 1):
        yield f"reach {n}/{len(pieces)} {key} {piece}"


def from_logs(logs: Iterable[str]) -> dict[str, dict[str, list[str]]]:
    held: dict[str, dict[int, str]] = defaultdict(dict)
    size: dict[str, int] = {}
    for text in logs:
        for line in text.splitlines():
            m = LINE.search(line)
            if m:
                held[m[3]][int(m[1])] = m[4]
                size[m[3]] = int(m[2])
    short = [k for k, got in held.items() if len(got) != size[k]]
    if short:
        raise SystemExit(f"{len(short)} of {len(held)} records in these logs are cut")
    return merge(
        unpack(base64.b64decode("".join(got[i] for i in sorted(got)))) for _, got in sorted(held.items())
    )


RECORDER: Recorder | None = None
if wanted():
    RECORDER = Recorder()
    RECORDER.start()
