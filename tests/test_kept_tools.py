from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"kept_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _stand_in(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\n{body}")
    path.chmod(0o755)


def _run_script(tmp_path: Path, script: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPTS / script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        env={
            "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "FAKE": str(tmp_path),
            **env,
        },
    )


FAKE_CLOCK = """unset SECONDS
SECONDS=0
sleep() { SECONDS=$((SECONDS + $1 * 100)); echo "$SECONDS" > "$FAKE/clock"; }
"""

MEASURE_DOCKER = """
with open(Path(os.environ["FAKE"]) / "docker.log", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "stats":
    print("100MiB / 1.5GiB")
"""

MEASURE_CURL = """
fake = Path(os.environ["FAKE"])
url = next(a for a in sys.argv if a.startswith("http"))
clock = fake / "clock"
now = int(clock.read_text()) if clock.exists() else 0
cancelled = fake / "cancelled"
if url.endswith("/precons"):
    print(json.dumps({"precons": [{"name": f"Precon {n}"} for n in range(6)]}))
elif "DELETE" in sys.argv:
    cancelled.write_text("3")
    with open(fake / "deletes", "a") as log:
        log.write(f"{now}\\n")
elif "POST" in sys.argv:
    cancelled.unlink(missing_ok=True)
    (fake / "started").write_text(str(now))
    print(json.dumps({"id": "job1"}))
elif "/jobs/" in url:
    ran = now - int((fake / "started").read_text())
    state = "done" if ran >= int(os.environ["TAKES"]) else "running"
    if cancelled.exists():
        left = int(cancelled.read_text())
        cancelled.write_text(str(left - 1))
        state = "running" if left > 0 else "cancelled"
    print(json.dumps({"state": state, "results": [], "games_requested": 15}))
"""


def _measure_forge(tmp_path: Path, takes: int) -> str:
    _stand_in(tmp_path / "bin", "docker", MEASURE_DOCKER)
    _stand_in(tmp_path / "bin", "curl", MEASURE_CURL)
    (tmp_path / "clock.sh").write_text(FAKE_CLOCK)
    result = _run_script(
        tmp_path,
        "ci_measure_forge.sh",
        "forge:invented",
        BASH_ENV=str(tmp_path / "clock.sh"),
        TAKES=str(takes),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"),
    )
    assert result.returncode == 0, result.stderr
    return (tmp_path / "summary.md").read_text()


def test_a_measured_run_gets_no_swap_so_an_over_budget_run_is_killed_not_hidden(tmp_path: Path):
    _measure_forge(tmp_path, takes=200)
    calls = [json.loads(line) for line in (tmp_path / "docker.log").read_text().splitlines()]
    runs = [c for c in calls if c[0] == "run"]
    assert runs
    for run in runs:
        flags = dict(zip(run, run[1:], strict=False))
        assert flags["--memory-swap"] == flags["--memory"]


def test_a_measured_run_that_never_ends_is_stopped_at_50_minutes_and_reported_unfinished(
    tmp_path: Path,
):
    out = _measure_forge(tmp_path, takes=10**9)
    stops = [int(t) for t in (tmp_path / "deletes").read_text().split()]
    assert len(stops) == 3
    assert 50 * 60 <= stops[0] <= 55 * 60
    assert out.count("cut off at the time limit: yes") == 3


def test_a_measured_run_of_45_minutes_is_left_to_finish(tmp_path: Path):
    out = _measure_forge(tmp_path, takes=45 * 60)
    assert not (tmp_path / "deletes").exists()
    assert out.count("cut off at the time limit: no") == 3


def test_a_stopped_run_is_reported_only_after_the_service_says_its_games_have_stopped(
    tmp_path: Path,
):
    out = _measure_forge(tmp_path, takes=10**9)
    lines = [line for line in out.splitlines() if line.startswith("asked ")]
    assert len(lines) == 3
    assert all("state cancelled" in line for line in lines), lines


SMOKE_FORGE_CURL = """
fake = Path(os.environ["FAKE"])
url = next(a for a in sys.argv if a.startswith("http"))
if url.endswith("/health"):
    print(json.dumps({"cards": 40000}))
elif url.endswith("/check"):
    names = {"liesa, forgotten archangel": "Liesa, Forgotten Archangel",
             "Fire // Ice": "Fire // Ice", "Not A Real Card": None}
    print(json.dumps({"resolved": names}))
elif url.endswith("/precons"):
    print(json.dumps({"precons": [{"name": f"Precon {n}"} for n in range(6)]}))
elif "-d" in sys.argv:
    body = sys.argv[sys.argv.index("-d") + 1]
    (fake / "last").write_text(body)
    with open(fake / "jobs", "a") as log:
        log.write(body + "\\n")
    print(json.dumps({"id": "job1"}))
elif "/jobs/" in url:
    games = json.loads((fake / "last").read_text())["games"]
    print(json.dumps({"state": "done", "games_done": games,
                      "results": [{"winner": "a", "draw": False}]}))
"""


def test_the_forge_smoke_plays_a_four_player_commander_game_of_the_newest_precons(tmp_path: Path):
    _stand_in(
        tmp_path / "bin",
        "docker",
        'print("Uid:\\t1234" if "grep" in sys.argv else "1000" if "choom" in sys.argv else "")',
    )
    _stand_in(tmp_path / "bin", "curl", SMOKE_FORGE_CURL)
    _run_script(tmp_path, "ci_smoke_forge.sh", "forge:invented")
    jobs = [json.loads(line) for line in (tmp_path / "jobs").read_text().splitlines()]
    game = next(j for j in jobs if j["format"] == "Commander")
    assert game["games"] == 1
    assert [d["precon"] for d in game["decks"]] == [f"Precon {n}" for n in range(4)]


SMOKE_GATEWAY_DOCKER = """
args = sys.argv[1:]
if "/proc/1/status" in args:
    print("Uid:\\t" + "\\t".join([os.environ["PID1_UID"]] * 4))
elif "id" in args:
    print("1234")
"""

SMOKE_GATEWAY_CURL = """
url = next(a for a in sys.argv if a.startswith("http"))
if url.endswith("/healthz"):
    print(json.dumps({"status": "ok"}))
elif url.endswith("/mcp"):
    print("401")
elif url.endswith("/oauth-authorization-server"):
    print(json.dumps({"authorization_endpoint": "https://mtg.example.test/authorize"}))
elif url.endswith("/marketplace.json"):
    print(json.dumps({"sha256": "0"}))
else:
    print("claude plugin install")
"""


@pytest.mark.parametrize(("uid", "passes"), [("1234", True), ("0", False)])
def test_the_gateway_smoke_fails_unless_pid_1_itself_runs_as_the_requested_user(
    tmp_path: Path, uid: str, passes: bool
):
    _stand_in(tmp_path / "bin", "docker", SMOKE_GATEWAY_DOCKER)
    _stand_in(tmp_path / "bin", "curl", SMOKE_GATEWAY_CURL)
    r = _run_script(
        tmp_path,
        "ci_smoke_gateway.sh",
        "gateway:invented",
        PID1_UID=uid,
        RUNNER_TEMP=str(tmp_path),
    )
    assert (r.returncode == 0) is passes, r.stderr


ANSWER = (
    "kraken Aesi merfolk $1 Sol Ring landfall 2020-01-01 combo week salt reap "
    "Invented_ABC 1 card 0 or less life deathtouch deck size legal 50.11% turn land cut"
)


def _smoke(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    owner: httpx.Response | None = None,
    answers: dict[str, str] | None = None,
    extra_tool: str | None = None,
) -> tuple[int, dict[str, dict[str, Any]], list[str]]:
    monkeypatch.setenv("LIVE_SMOKE_DECK_ID", "4242")
    smoke = _load(monkeypatch, "live_research_smoke")
    events: list[str] = []
    if extra_tool:
        monkeypatch.setattr(smoke, "ALLOWED_TOOLS", smoke.ALLOWED_TOOLS | {extra_tool})
    reply = owner or httpx.Response(200, json={"owner": {"username": "invented"}})

    def get(url: str, **_: Any) -> httpx.Response:
        reply.request = httpx.Request("GET", url)
        return reply

    monkeypatch.setattr(httpx, "get", get)

    class Session:
        def __init__(self, *_: Any) -> None:
            pass

        async def __aenter__(self) -> Session:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def initialize(self) -> None:
            return None

        async def list_tools(self) -> SimpleNamespace:
            names = smoke.ALLOWED_TOOLS | {tool for tool, _, _ in smoke.calls("invented")}
            return SimpleNamespace(tools=[SimpleNamespace(name=n) for n in names])

        async def call_tool(self, name: str, _params: dict[str, Any]) -> SimpleNamespace:
            if name != "whoami":
                events.append("call")
            text = (answers or {}).get(name, ANSWER)
            return SimpleNamespace(content=[SimpleNamespace(text=text)], is_error=False)

    class Stream:
        def __init__(self, *_: Any, **__: Any) -> None:
            pass

        async def __aenter__(self) -> tuple[None, None]:
            return None, None

        async def __aexit__(self, *_: object) -> None:
            return None

    async def sleep(seconds: float) -> None:
        events.append(f"pause {seconds}")

    monkeypatch.setattr(smoke, "ClientSession", Session)
    monkeypatch.setattr(smoke, "streamable_http_client", Stream)
    monkeypatch.setattr(smoke, "asyncio", SimpleNamespace(run=asyncio.run, sleep=sleep))
    token = tmp_path / "token"
    token.write_text("invented")
    out = tmp_path / "results.json"
    argv = ["smoke", "--url", "https://gateway.example.test/mcp"]
    monkeypatch.setattr(sys, "argv", [*argv, "--token-file", str(token), "--out", str(out)])
    code = smoke.main()
    rows = {row["tool"]: row for row in json.loads(out.read_text())["results"]}
    return code, rows, events


def test_the_research_smoke_passes_only_when_every_allowed_tool_was_called_and_passed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    code, rows, _ = _smoke(monkeypatch, tmp_path)
    assert code == 0, [r for r in rows.values() if r["status"] != "pass"]
    code, rows, _ = _smoke(monkeypatch, tmp_path, extra_tool="invented_tool")
    assert code == 1
    assert rows["invented_tool"]["status"] == "fail"


def test_failure_text_without_an_mcp_error_still_fails_the_research_smoke(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    answers = {"scryfall_named": f"Error: the upstream is down. {ANSWER}"}
    code, rows, _ = _smoke(monkeypatch, tmp_path, answers=answers)
    assert code == 1
    assert rows["scryfall_named"]["status"] == "fail"


@pytest.mark.parametrize(
    "owner",
    [
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=["not an object"]),
        httpx.Response(503),
    ],
)
def test_a_deck_owner_that_cannot_be_read_is_reported_and_the_smoke_still_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, owner: httpx.Response
):
    code, rows, _ = _smoke(monkeypatch, tmp_path, owner=owner)
    assert code == 1
    assert [t for t, r in rows.items() if r["status"] != "pass"] == ["archidekt_user_decks"]
    assert rows["archidekt_user_decks"]["problems"] == ["deck owner unknown"]


def test_the_research_smoke_pauses_between_calls_to_be_polite_to_public_apis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    _, _, events = _smoke(monkeypatch, tmp_path)
    calls = [i for i, e in enumerate(events) if e == "call"]
    assert len(calls) > 1
    for before, after in zip(calls, calls[1:], strict=False):
        pauses = [float(e.split()[1]) for e in events[before + 1 : after]]
        assert sum(pauses) >= 0.5


def _screenshots(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    pytest.importorskip("playwright")
    monkeypatch.setenv("SCAN_LIVE", "1")
    return _load(monkeypatch, "make_doc_screenshots")


class _Route:
    def __init__(self, url: str) -> None:
        self.request = SimpleNamespace(url=url, method="GET", headers={}, post_data_buffer=None)
        self.answer: dict[str, Any] = {}

    def fulfill(self, **answer: Any) -> None:
        self.answer = answer


class _Browser:
    def __init__(self, png: bytes) -> None:
        self.png = png
        self.pages: list[str] = []
        self.shots: dict[str, dict[str, int]] = {}
        self.content: dict[str, int] = {}

    def __enter__(self) -> SimpleNamespace:
        return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **_: self))

    def __exit__(self, *_: object) -> None:
        return None

    def close(self) -> None:
        return None

    def new_context(self, *, viewport: dict[str, int], **_: Any) -> _Context:
        return _Context(self, dict(viewport))


class _Context:
    def __init__(self, browser: _Browser, viewport: dict[str, int]) -> None:
        self.browser = browser
        self.viewport_size = viewport
        self.handlers: dict[str, Any] = {}
        self.request = SimpleNamespace(fetch=self.fetch)
        self.wait_for_timeout = lambda _ms: None

    def fetch(self, url: str, *, method: str, headers: dict[str, str], data: Any) -> SimpleNamespace:
        r = httpx.request(method, url, headers=headers, content=data)
        return SimpleNamespace(status=r.status_code, headers=dict(r.headers), body=lambda: r.content)

    def route(self, pattern: str, handler: Any) -> None:
        self.handlers[pattern] = handler

    def new_page(self) -> _Context:
        return self

    def close(self) -> None:
        return None

    def goto(self, url: str, **_: Any) -> None:
        route = _Route(url)
        next(h for p, h in self.handlers.items() if url.startswith(p.rstrip("*")))(route)
        assert route.answer["status"] == 200
        self.browser.pages.append(route.answer["body"].decode())

    def evaluate(self, _js: str) -> int:
        height = self.viewport_size["height"]
        return self.browser.content.get(str(height), self.browser.content.get("else", 500))

    def set_viewport_size(self, size: dict[str, int]) -> None:
        self.viewport_size = dict(size)

    def screenshot(self, *, path: str, **_: Any) -> None:
        self.browser.shots[Path(path).stem] = dict(self.viewport_size)
        Path(path).write_bytes(self.browser.png)

    def title(self) -> str:
        return "Invented"


def _png() -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (200, 200), (20, 30, 40)).save(buf, "PNG", compress_level=0)
    return buf.getvalue()


def _take(
    monkeypatch: pytest.MonkeyPatch,
    out: Path,
    content: dict[str, int],
    *,
    png: bytes | None = None,
    without_pillow: bool = False,
) -> _Browser:
    import playwright.sync_api

    shots = _screenshots(monkeypatch)
    browser = _Browser(png or _png())
    browser.content = content
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", lambda: browser)
    monkeypatch.setattr(shots, "_chromium_path", lambda: None)
    monkeypatch.setattr(shots, "PAGES", {"deck": shots.PAGES["deck"]})
    if without_pillow:
        monkeypatch.setitem(sys.modules, "PIL", None)
    assert shots.main(out) == 0
    return browser


def test_screenshot_pages_of_the_sample_deck_draw_card_pictures_not_placeholders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    from mtg_gateway.archidekt_csv import parse_export

    browser = _take(monkeypatch, tmp_path, {})
    export = (ROOT / "tests" / "fixtures" / "sample_deck.csv").read_text(encoding="utf-8")
    ids = {c.scryfall_id for c in parse_export(export) if c.scryfall_id}
    drawn = set(re.findall(r"cards\.scryfall\.io/[^\"' ]*?/([0-9a-f-]{36})\.jpg", browser.pages[0]))
    assert len(drawn & ids) > 10


def test_a_phone_shot_is_its_screen_while_a_desktop_page_is_shown_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    browser = _take(monkeypatch, tmp_path, {"else": 1500})
    assert browser.shots["deck-phone"] == {"width": 412, "height": 915}
    assert browser.shots["deck-desktop"] == {"width": 1280, "height": 1500}


def test_a_page_whose_height_follows_the_window_is_still_shown_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    browser = _take(monkeypatch, tmp_path, {"800": 1200, "else": 1350})
    assert browser.shots["deck-desktop"]["height"] == 1350


def test_screenshots_are_still_written_uncompressed_without_pillow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    png = _png()
    with monkeypatch.context() as patched:
        _take(patched, tmp_path / "with", {})
    assert (tmp_path / "with" / "deck-phone.png").stat().st_size < len(png)
    try:
        _take(monkeypatch, tmp_path / "without", {}, png=png, without_pillow=True)
        missing = None
    except ImportError as raised:
        missing = raised
    assert missing is None, missing
    assert (tmp_path / "without" / "deck-phone.png").read_bytes() == png


def test_screenshots_without_network_get_a_failed_picture_instead_of_stopping(
    monkeypatch: pytest.MonkeyPatch,
):
    shots = _screenshots(monkeypatch)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network", request=request)

    routes = shots.Routes(None)
    monkeypatch.setattr(routes, "http", httpx.Client(transport=httpx.MockTransport(refuse)))
    handlers: dict[str, Any] = {}
    routes.install(SimpleNamespace(route=handlers.__setitem__), None)
    picture = next(h for p, h in handlers.items() if "scryfall" in p)
    route = _Route("https://cards.scryfall.io/invented.jpg")
    try:
        picture(route)
        stopped = None
    except httpx.HTTPError as raised:
        stopped = raised
    assert stopped is None, stopped
    assert route.answer["status"] >= 400


def test_the_screenshot_script_stands_the_offline_guard_aside_so_pictures_can_be_fetched():
    pytest.importorskip("playwright")
    program = f"""
import runpy, socket
socket.getaddrinfo = lambda host, *a, **k: ["looked up " + host]
runpy.run_path({str(SCRIPTS / "make_doc_screenshots.py")!r}, run_name="loaded")
print(socket.getaddrinfo("cards.scryfall.io", 443))
"""
    env = {k: v for k, v in os.environ.items() if k not in ("SCAN_LIVE", "E2E_PUBLIC_URL")}
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT)])
    r = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, env=env, timeout=120)
    assert "looked up cards.scryfall.io" in r.stdout, r.stderr


def test_the_scanner_measurement_runs_the_checkouts_code_not_an_installed_copy(tmp_path: Path):
    installed = tmp_path / "mtg_gateway"
    installed.mkdir()
    (installed / "__init__.py").write_text("raise SystemExit('the installed copy was measured')\n")
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "measure_scanner.py"), "--help"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        timeout=120,
    )
    assert r.returncode == 0, r.stderr


def test_scanner_labels_match_scryfalls_lower_case_sets_and_unpadded_numbers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    ms = _load(monkeypatch, "measure_scanner")
    (tmp_path / "a.jpg").write_bytes(b"x")
    labels = tmp_path / "labels.csv"
    labels.write_text("file,name,set,number\na.jpg,Sol Ring,FRC,0021\n")
    [label], _ = ms.read_labels(tmp_path, labels)
    assert (label.set, label.number) == ("frc", "21")


def test_the_scanner_template_never_overwrites_a_filled_in_labels_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    ms = _load(monkeypatch, "measure_scanner")
    labels = tmp_path / "labels.csv"
    labels.write_text("file,name\na.jpg,Sol Ring\n")
    with pytest.raises(FileExistsError):
        ms.write_template(tmp_path)
    assert labels.read_text() == "file,name\na.jpg,Sol Ring\n"


@pytest.mark.parametrize("found", [True, False])
def test_a_failed_scanner_read_still_says_whether_the_cards_edges_were_found(
    monkeypatch: pytest.MonkeyPatch, found: bool
):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    ms = _load(monkeypatch, "measure_scanner")
    program = f"""
const flat = {"{sideways: false}" if found else "null"};
globalThis.window = {{__scan: {{state: {{pending: null}},
  flattenCard: () => flat, scanFile: async () => {{}}}}}};
globalThis.createImageBitmap = async () => ({{width: 100, height: 140}});
globalThis.document = {{querySelector: () => null,
  createElement: () => ({{getContext: () => ({{drawImage: () => {{}}}})}})}};
globalThis.fetch = async () => ({{blob: async () => new Blob(['x']), json: async () => ({{}})}});
({ms.MEASURE_JS})(0).then((r) => console.log(JSON.stringify(r)));
"""
    r = subprocess.run([node, "-e", program], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    read = json.loads(r.stdout)
    assert read["page"] is None
    assert read["edges"] is found


def test_the_scanner_measurement_learns_every_printing_so_any_of_them_is_matched_by_its_art(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    import base64
    import random

    import playwright.sync_api
    from PIL import Image

    from mtg_gateway.scan.art import art_hash
    from mtg_gateway.scan.scryfall import ScryfallClient

    from .fake_scryfall import FakeScryfall

    ms = _load(monkeypatch, "measure_scanner")
    sf = FakeScryfall()
    printings = [c for c in sf.cards if c["name"] == "Sol Ring" and c.get("image_uris")]
    assert len(printings) > 1
    pictures: dict[str, bytes] = {}
    probes: list[str] = []
    for seed, card in enumerate(printings):
        rng = random.Random(seed)
        tiny = Image.new("RGB", (9, 12))
        tiny.putdata([(rng.randrange(256),) * 3 for _ in range(108)])
        jpeg = BytesIO()
        tiny.resize((146, 204), Image.Resampling.BILINEAR).save(jpeg, "JPEG", quality=95)
        pictures[card["image_uris"]["small"]] = jpeg.getvalue()
        probes.append(base64.b64encode(art_hash(Image.open(jpeg).convert("RGB"))).decode())

    def image(request: httpx.Request) -> httpx.Response:
        body = pictures.get(str(request.url))
        if body is None:
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": "image/jpeg"})

    def bench() -> Any:
        return ms.Bench(
            tmp_path / "cache.sqlite",
            ScryfallClient("https://scryfall.test", min_interval=0.0, http=sf.client()),
            image_http=httpx.AsyncClient(transport=httpx.MockTransport(image)),
            image_interval=0.0,
        )

    def evaluate(js: str, i: int | None = None) -> Any:
        return "ready" if i is None else {"request": {"art_hash": probes[i]}}

    page = SimpleNamespace(goto=lambda *_: None, wait_for_function=lambda *_, **__: None, evaluate=evaluate)
    context = SimpleNamespace(add_init_script=lambda _js: None, new_page=lambda: page)
    browser = SimpleNamespace(new_context=lambda **_: context, close=lambda: None)

    class Playwright:
        def __enter__(self) -> SimpleNamespace:
            return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **_: browser))

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(playwright.sync_api, "sync_playwright", Playwright)
    labels = []
    for n, card in enumerate(printings):
        (tmp_path / f"{n}.jpg").write_bytes(b"x")
        labels.append(ms.Label(f"{n}.jpg", "Sol Ring", card["set"], card["collector_number"]))
    rows = ms.measure(tmp_path, labels, bench)
    assert [r["art"]["main_distance"] for r in rows] == [0] * len(printings)
