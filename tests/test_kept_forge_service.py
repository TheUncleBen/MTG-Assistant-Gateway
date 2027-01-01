from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
FORGE = ROOT / "docker" / "forge"
JAR = "forge-gui-desktop-1.0-jar-with-dependencies.jar"
Load = Callable[..., ModuleType]


def _module(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"kept_{name}", FORGE / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Load:
    def _load(cards: tuple[str, ...] = ("Sol Ring", "Forest"), precons: list | None = None, **env: str):
        for key in [k for k in os.environ if k.startswith("FORGE_")]:
            monkeypatch.delenv(key)
        (tmp_path / "names.txt").write_text("\n".join(cards), "utf-8")
        (tmp_path / "precons.json").write_text(json.dumps(precons or []), "utf-8")
        (tmp_path / "forge").mkdir(exist_ok=True)
        (tmp_path / "forge" / JAR).write_text("")
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        settings = {
            "FORGE_HOME": str(tmp_path / "forge"),
            "FORGE_NAMES": str(tmp_path / "names.txt"),
            "FORGE_ALIASES": str(tmp_path / "aliases.json"),
            "FORGE_PRECONS": str(tmp_path / "precons.json"),
            "FORGE_MAX_PARALLEL": "1",
            **env,
        }
        for key, value in settings.items():
            monkeypatch.setenv(key, value)
        return _module("forge_service")

    return _load


class Proc:
    def __init__(self, cmd: list[str], lines: list[str], held: bool) -> None:
        self.cmd = cmd
        self.lines = lines
        self.gate = threading.Event()
        if not held:
            self.gate.set()
        self.pid = 4242
        self.code = 0
        self.stdout = self

    def __iter__(self):
        yield from self.lines
        assert self.gate.wait(20)

    def close(self) -> None:
        pass

    def poll(self) -> int | None:
        return None

    def wait(self) -> int:
        return self.code


class Java:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, held: bool = False, lines: list[str] | None = None):
        self.procs: list[Proc] = []
        self.started = threading.Semaphore(0)
        self.fail_first = False
        self.held = held
        self.lines = lines or ["Game 1 ended in 5 ms. Ai(1)-D1 has won!"]
        monkeypatch.setattr(subprocess, "Popen", self)

    def __call__(self, cmd: list[str], **kwargs: Any) -> Proc:
        if self.fail_first:
            self.fail_first = False
            raise ValueError("java would not start")
        proc = Proc(cmd, self.lines, self.held)
        self.procs.append(proc)
        self.started.release()
        return proc

    def wait_for(self, count: int) -> None:
        for _ in range(count):
            assert self.started.acquire(timeout=10)


class Wire:
    def __init__(self, request: bytes) -> None:
        self.request = io.BytesIO(request)
        self.sent = b""

    def makefile(self, mode: str, buffering: int = -1) -> io.BytesIO:
        return self.request

    def settimeout(self, seconds: float) -> None:
        pass

    def sendall(self, data: bytes) -> None:
        self.sent += bytes(data)


def _call(service: ModuleType, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    raw = json.dumps(body).encode() if body is not None else b""
    head = f"{method} {path} HTTP/1.0\r\nContent-Length: {len(raw)}\r\n\r\n"
    wire = Wire(head.encode() + raw)
    service.Handler(wire, ("192.0.2.1", 1), None)
    top, _, payload = wire.sent.partition(b"\r\n\r\n")
    return int(top.split()[1]), json.loads(payload)


DECK = {"commander": ["Sol Ring"], "main": [[99, "Forest"]]}


def _request(**more: Any) -> dict[str, Any]:
    return {"games": 1, "decks": [DECK, DECK], **more}


def _job(service: ModuleType, games: int = 1, parallel: int = 1, solo: dict | None = None):
    return service.Job([DECK, DECK], games, "Commander", 42, parallel, solo)


def test_a_cgroup_v1_memory_limit_that_means_none_does_not_count_as_memory(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "/sys/fs/cgroup/cpu.max": "1600000 100000",
        "/sys/fs/cgroup/memory/memory.limit_in_bytes": "9223372036854771712",
        "/proc/meminfo": "MemTotal:        2000000 kB",
    }
    real = Path.read_text

    def read_text(path: Path, *args: Any, **kwargs: Any) -> str:
        name = str(path)
        if name.startswith(("/sys/fs/cgroup", "/proc/meminfo")):
            if name not in files:
                raise FileNotFoundError(name)
            return files[name]
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    service = load(FORGE_MAX_PARALLEL="")
    assert _call(service, "GET", "/health")[1]["max_parallel"] == 1


def test_a_game_is_given_longer_than_forge_s_two_minutes_and_ends_within_a_five_minute_report(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, java = load(), Java(monkeypatch)
    service.run_job(_job(service))
    cmd = java.procs[0].cmd
    assert 120 < int(cmd[cmd.index("-c") + 1]) <= 300


def test_only_what_forge_says_before_the_first_turn_is_read_as_a_loading_problem(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [
        "Could not load card Invented Relic",
        "Turn: Turn 1 (Ai(1)-D1)",
        "Ai(1)-D1 cannot find a target",
        "Game 1 ended in 5 ms. Ai(1)-D1 has won!",
    ]
    service = load()
    Java(monkeypatch, lines=lines)
    job = _job(service, solo={"opponents": 1, "until_turn": 5})
    service.run_job(job)
    assert job.view()["load_problems"] == ["Could not load card Invented Relic"]


def test_the_desktop_launcher_is_run_even_beside_the_mobile_one(
    load: Load, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, java = load(), Java(monkeypatch)
    (tmp_path / "forge" / "forge-gui-mobile-dev-1.0-jar-with-dependencies.jar").write_text("")
    service.run_job(_job(service))
    cmd = java.procs[0].cmd
    assert Path(cmd[cmd.index("-jar") + 1]).name == JAR


def test_a_game_stopped_for_time_is_a_draw_even_when_a_winner_is_printed(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = load()
    Java(monkeypatch, lines=["Stopping slow match as draw", "Game 1 ended in 5 ms. Ai(1)-D1 has won!"])
    job = _job(service)
    service.run_job(job)
    (game,) = job.view()["results"]
    assert (game["draw"], game["winner"], game["stopped_slow"]) == (True, None, True)
    assert "winner_text" not in game


def test_a_missing_jar_fails_the_job_on_the_job_itself_before_any_group_starts(
    load: Load, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, java = load(), Java(monkeypatch)
    (tmp_path / "forge" / JAR).unlink()
    job = _job(service, games=3)
    service.run_job(job)
    view = job.view()
    assert view["state"] == "failed" and view["run_s"] is None and not java.procs
    (said,) = view["log_tail"]
    assert "no Forge jar" in said
    assert _call(service, "GET", "/health")[0] == 200


def test_one_group_that_blows_up_fails_the_job_but_the_others_still_play(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, java = load(), Java(monkeypatch)
    java.fail_first = True
    job = _job(service, games=3)
    service.run_job(job)
    view = job.view()
    assert view["state"] == "failed" and view["games_done"] == 2
    assert [s["state"] for s in view["slices"]] == ["failed", "done", "done"]
    assert any("java would not start" in line for line in view["log_tail"])


def test_a_run_gives_back_all_but_one_place_while_another_job_waits(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = load(FORGE_MAX_PARALLEL="3")
    java = Java(monkeypatch, held=True)
    job = _job(service, games=9, parallel=3)
    slots = service.take_places(job)
    assert slots == [0, 1, 2]
    thread = threading.Thread(target=service.run_job, args=(job, slots), daemon=True)
    thread.start()
    java.wait_for(3)
    service.HELD.append(_job(service))

    def freed(count: int) -> bool:
        with service.PLACES:
            return service.PLACES.wait_for(lambda: len(service.FREE_PLACES) == count, timeout=5)

    java.procs[0].gate.set()
    one = freed(1)
    java.procs[1].gate.set()
    two = freed(2)
    java.held = False
    for proc in list(java.procs):
        proc.gate.set()
    thread.join(20)
    assert not thread.is_alive()
    assert one and two


class Stop:
    @property
    def state(self) -> str:
        raise SystemExit


def test_waiting_jobs_start_in_the_order_they_came(load: Load, monkeypatch: pytest.MonkeyPatch) -> None:
    service, java = load(), Java(monkeypatch)
    for seed in (11, 22, 33):
        assert _call(service, "POST", "/jobs", _request(seed=seed))[0] == 202

    def run() -> None:
        try:
            service.worker()
        except SystemExit:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    java.wait_for(3)
    service.QUEUE.put(Stop())
    thread.join(10)
    assert not thread.is_alive()
    assert [int(p.cmd[p.cmd.index("-s") + 1]) for p in java.procs] == [11, 22, 33]


def test_a_cancelled_job_stops_waiting_for_a_place_within_seconds(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = load()
    assert service.take_places(_job(service)) == [0]
    asleep = threading.Event()

    class Watched(threading.Condition):
        def wait(self, timeout: float | None = None) -> bool:
            asleep.set()
            return super().wait(timeout)

    monkeypatch.setattr(service, "PLACES", Watched())
    job_id = _call(service, "POST", "/jobs", _request())[1]["id"]
    got: list[object] = []
    thread = threading.Thread(
        target=lambda: got.append(service.take_places(service.JOBS[job_id])), daemon=True
    )
    thread.start()
    assert asleep.wait(10)
    assert _call(service, "DELETE", f"/jobs/{job_id}")[1]["state"] == "cancelled"
    thread.join(5)
    stuck = thread.is_alive()
    with service.PLACES:
        service.PLACES.notify_all()
    thread.join(5)
    assert not stuck and got == [None]


def test_a_job_takes_only_the_places_it_asked_for_so_the_next_can_play_beside_it(load: Load) -> None:
    service = load(FORGE_MAX_PARALLEL="3")
    assert len(service.take_places(_job(service, games=3, parallel=1))) == 1
    assert _call(service, "GET", "/health")[1]["free_places"] == 2


def test_at_the_job_s_time_limit_the_running_groups_are_killed(
    load: Load, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, java = load(), Java(monkeypatch, held=True)
    monkeypatch.setattr(service, "JOB_TIMEOUT", 0.5)
    killed: list[int] = []

    def killpg(pid: int, sig: int) -> None:
        killed.append(pid)
        java.procs[0].code = -sig
        java.procs[0].gate.set()

    monkeypatch.setattr(os, "killpg", killpg)
    job = _job(service)
    thread = threading.Thread(target=service.run_job, args=(job,), daemon=True)
    thread.start()
    thread.join(5)
    late = thread.is_alive()
    for proc in java.procs:
        proc.gate.set()
    thread.join(10)
    assert not late and killed == [4242]
    assert job.view()["state"] == "timeout"


def test_the_precon_list_gives_the_gateway_each_precon_s_bracket(load: Load) -> None:
    precon = {"name": "Invented Deck", "release_date": "2026-01-01", "commander": ["Sol Ring"]}
    service = load(precons=[{**precon, "main": [[99, "Forest"]], "bracket": 3}])
    (listed,) = _call(service, "GET", "/precons")[1]["precons"]
    assert listed["bracket"] == 3


@pytest.mark.parametrize("seed", [-1, -(2**62)])
def test_a_negative_seed_is_refused_because_forge_would_read_it_as_a_flag(load: Load, seed: int) -> None:
    status, answer = _call(load(), "POST", "/jobs", _request(seed=seed))
    assert status == 400 and "seed" in answer["error"]


def test_asking_for_more_places_than_allowed_plays_as_many_as_allowed(load: Load) -> None:
    service = load(FORGE_MAX_PARALLEL="2")
    status, job = _call(service, "POST", "/jobs", _request(games=8, parallel=8))
    assert status == 202 and job["parallel"] == 2


def _build_names(tmp_path: Path, cards: list[str], scryfall: dict | None) -> subprocess.CompletedProcess:
    folder = tmp_path / "res-root" / "res" / "cardsfolder"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "cardsfolder.zip", "w") as z:
        filler = [f"Filler {i}" for i in range(20000)]
        z.writestr("all.txt", "".join(f"Name:{n}\n" for n in [*filler, *cards]))
    listing = tmp_path / "scryfall.json"
    if scryfall is not None:
        listing.write_text(json.dumps(scryfall), "utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(FORGE / "build_names.py"),
            str(tmp_path / "res-root"),
            str(tmp_path / "index" / "names.txt"),
            str(listing),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _built_service(load: Load, tmp_path: Path) -> ModuleType:
    index = tmp_path / "index"
    return load(FORGE_NAMES=str(index / "names.txt"), FORGE_ALIASES=str(index / "aliases.json"))


def test_without_the_scryfall_list_the_names_are_still_built_with_no_aliases(tmp_path: Path) -> None:
    done = _build_names(tmp_path, ["Sol Ring"], None)
    assert done.returncode == 0, done.stderr
    assert "Sol Ring" in (tmp_path / "index" / "names.txt").read_text("utf-8").splitlines()
    assert json.loads((tmp_path / "index" / "aliases.json").read_text("utf-8")) == {}


def test_a_two_faced_card_forge_knows_by_face_resolves_to_its_front_face(load: Load, tmp_path: Path) -> None:
    full = "Zed Front // Abyss Back"
    done = _build_names(tmp_path, ["Zed Front", "Abyss Back"], {full: ["Abyss Back", "Zed Front"]})
    assert done.returncode == 0, done.stderr
    assert _built_service(load, tmp_path).resolve(full) == "Zed Front"


def test_another_printed_name_is_matched_as_loosely_as_the_service_matches(
    load: Load, tmp_path: Path
) -> None:
    done = _build_names(tmp_path, ["Seance's Echo"], {"Invented Name": ["Séance’s  Echo"]})
    assert done.returncode == 0, done.stderr
    assert _built_service(load, tmp_path).resolve("Invented Name") == "Seance's Echo"


def _tool(tmp_path: Path, names: list[str], script: str, *args: str) -> subprocess.CompletedProcess:
    (tmp_path / "names.txt").write_text("\n".join(names), "utf-8")
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "FORGE_NAMES": str(tmp_path / "names.txt"),
        "FORGE_ALIASES": str(tmp_path / "aliases.json"),
    }
    return subprocess.run(
        [sys.executable, str(FORGE / script), *args], capture_output=True, text=True, env=env
    )


def test_coverage_counts_a_card_the_service_would_find_by_face_or_other_name(tmp_path: Path) -> None:
    (tmp_path / "aliases.json").write_text(json.dumps({"New Lantern": "Old Lantern"}))
    pool = tmp_path / "pool.json"
    pool.write_text(json.dumps(["Fire // Ice", "New Lantern"]))
    done = _tool(tmp_path, ["Fire", "Ice", "Old Lantern"], "coverage.py", str(pool), "100")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 of 2" in done.stdout


def test_coverage_prints_every_card_forge_lacks(tmp_path: Path) -> None:
    lacking = [f"Absent Card {i:03d}" for i in range(300)]
    pool = tmp_path / "pool.json"
    pool.write_text(json.dumps(lacking))
    done = _tool(tmp_path, ["Forest"], "coverage.py", str(pool))
    assert done.returncode != 0
    assert all(name in done.stdout for name in lacking)


def _precon(name: str, card: str, bracket: int = 2) -> dict[str, Any]:
    return {"name": name, "commander": [card], "main": [[99, "Forest"]], "bracket": bracket}


def _filtered(tmp_path: Path, precons: list[dict], cards: list[str]) -> list[dict]:
    source, out = tmp_path / "in.json", tmp_path / "out.json"
    source.write_text(json.dumps(precons))
    done = _tool(tmp_path, ["Forest", *cards], "filter_precons.py", str(source), str(out))
    assert done.returncode == 0, done.stderr
    return json.loads(out.read_text())


def test_a_precon_with_a_card_forge_lacks_is_left_out(tmp_path: Path) -> None:
    precons = [_precon("Too New", "Unknown Card")] + [_precon(f"P{i}", f"C{i}") for i in range(3)]
    kept = _filtered(tmp_path, precons, ["C0", "C1", "C2"])
    assert [p["name"] for p in kept] == ["P0", "P1", "P2"]


def test_a_collector_s_edition_with_the_same_cards_takes_no_second_place(tmp_path: Path) -> None:
    precons = [_precon("Deck", "C0"), _precon("Deck Collector's Edition", "C0")]
    precons += [_precon("Second", "C1"), _precon("Third", "C2")]
    kept = _filtered(tmp_path, precons, ["C0", "C1", "C2"])
    assert [p["name"] for p in kept] == ["Deck", "Second", "Third"]


def test_enough_precons_are_kept_for_three_opponents_of_each_bracket(tmp_path: Path) -> None:
    precons = [_precon(f"P{i}", f"C{i}", 2 + i % 3) for i in range(40)]
    kept = _filtered(tmp_path, precons, [f"C{i}" for i in range(40)])
    counts = Counter(p["bracket"] for p in kept)
    assert all(counts[b] >= 3 for b in (2, 3, 4)), counts


CHANGERS = [f"Changer {i}" for i in range(12)]


def _listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict], list[tuple[str, float]]]:
    events: list[tuple[str, float]] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        url = request.full_url
        if "scryfall" in url:
            events.append(("scryfall", 0.0))
            second = "page=2" in url
            body = {
                "data": [{"name": n} for n in (CHANGERS[6:] if second else CHANGERS[:6])],
                "has_more": not second,
                "next_page": "https://api.scryfall.com/cards/search?page=2",
            }
        elif url.endswith("DeckList.json"):
            body = {
                "data": [
                    {
                        "type": "Commander Deck",
                        "releaseDate": f"2026-01-{99 - i:03d}",
                        "name": f"Deck {i}",
                        "fileName": f"d{i}",
                    }
                    for i in range(90)
                ]
            }
        else:
            i = int(url.rsplit("/d", 1)[1].removesuffix(".json"))
            held = {0: CHANGERS[:1], 1: CHANGERS[:4]}.get(i % 6, [])
            main = [{"name": f"Card {i}"}, {"name": "Forest", "count": 98 - len(held)}]
            body = {"data": {"commander": [{"name": f"Boss {i}"}], "mainBoard": main}}
            body["data"]["mainBoard"] += [{"name": n} for n in held]
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(time, "sleep", lambda seconds: events.append(("sleep", seconds)))
    out = tmp_path / "precons.json"
    _module("precons").main(str(out))
    return json.loads(out.read_text("utf-8")), events


def test_enough_precons_are_listed_that_each_bracket_has_a_few_after_a_quarter_drop_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed, _ = _listed(tmp_path, monkeypatch)
    playable = [p for i, p in enumerate(listed) if i % 4 != 3]
    cards = sorted({n for p in playable for n in [*p["commander"], *(c for _, c in p["main"])]})
    kept = _filtered(tmp_path, listed, cards)
    counts = Counter(p["bracket"] for p in kept)
    assert all(counts[b] >= 3 for b in (2, 3, 4)), counts


def test_requests_to_scryfall_are_spaced_by_at_least_fifty_milliseconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, events = _listed(tmp_path, monkeypatch)
    asked = [i for i, (kind, _) in enumerate(events) if kind == "scryfall"]
    assert len(asked) == 2
    assert sum(seconds for _, seconds in events[asked[0] + 1 : asked[1]]) >= 0.05
