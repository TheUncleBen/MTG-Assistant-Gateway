from __future__ import annotations

import os
import signal
import threading
import time
from pathlib import Path


def _below(pid: int) -> set[int]:
    parents: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            head, tail = stat.read_text().rsplit(")", 1)
        except OSError:
            continue
        parents.setdefault(int(tail.split()[1]), []).append(int(head.split()[0]))
    found, todo = set(), [pid]
    while todo:
        kids = parents.get(todo.pop(), [])
        found |= set(kids)
        todo += kids
    return found


class Watch:
    def __init__(self, patience: float) -> None:
        self.patience = patience
        self.hit = False
        self.turn = 0
        self.at = ""
        self.marks: list[tuple[list, int]] = []
        self._last = time.monotonic()
        self._older: set[int] = set()
        self._done = threading.Event()

    def __enter__(self) -> Watch:
        self._older = _below(os.getpid())
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()

    def page(self, turn: int, at: str, *lists: list) -> None:
        self.turn, self.at = turn, at
        self.marks = [(x, len(x)) for x in lists]
        self._last = time.monotonic()

    def _run(self) -> None:
        while not self._done.wait(min(1.0, self.patience / 4)):
            if time.monotonic() - self._last < self.patience:
                continue
            self.hit = True
            for pid in _below(os.getpid()) - self._older:
                try:
                    if b"--headless" in Path(f"/proc/{pid}/cmdline").read_bytes():
                        os.kill(pid, signal.SIGKILL)
                except OSError:
                    continue
            return


def with_a_new_browser(run, errors: list[str], patience: float) -> None:
    skip, before = 0, -1
    while True:
        with Watch(patience) as watch:
            try:
                run(watch, skip)
                return
            except Exception:
                if not watch.hit:
                    raise
        for found, size in watch.marks:
            del found[size:]
        print(f"the browser stopped answering on {watch.at}", flush=True)
        if watch.turn == before:
            errors.append(f"{watch.at}: the browser stopped answering twice")
        skip, before = watch.turn + (watch.turn == before), watch.turn
