"""The newer-release notice for admins (update_check.py): GitHub's answer is read strictly, only a
newer MAJOR.MINOR.PATCH counts, admins see it on every page, members never do, and the off switch
sends nothing."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from mtg_gateway import __version__, update_check
from mtg_gateway.config import load_settings

from .conftest import FakeIdP, Harness, make_settings, running
from .test_admin import NAVIGATE, _env, _with_admin, admin_browser
from .test_decks_and_proxy import Browser


def _bump(v: str) -> str:
    year, month, day = (int(x) for x in v.split(".")[:3])
    return (date(year, month, day) + timedelta(days=1)).strftime("%Y.%m.%d")


NEWER = _bump(__version__)


@pytest.fixture(autouse=True)
def fresh_state():
    saved = dict(update_check.last)
    yield
    update_check.last.clear()
    update_check.last.update(saved)


def _github(answer: dict | None, status: int = 200, seen: list | None = None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=answer or {})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _release(tag: str, **extra) -> dict:
    return {
        "tag_name": tag,
        "html_url": f"{update_check.RELEASES_PAGE}/tag/{tag}",
        "draft": False,
        "prerelease": False,
        **extra,
    }


def test_versions_parse_strictly() -> None:
    assert update_check.parse_version("v0.7.12") == (0, 7, 12, 0)
    assert update_check.parse_version("0.7.47") == (0, 7, 47, 0)
    for bad in (
        "v0.7",
        "0.7.12-rc1",
        "latest",
        "v01.2.3",
        "",
        None,
        7,
        "1.0.0",
        "3000.1.1",
        "2026.1.5",
        "999999.0.0",
    ):
        assert update_check.parse_version(bad) is None


def test_dated_versions_parse_with_leading_zeros_and_same_day_releases() -> None:
    assert update_check.parse_version("v2027.01.05") == (2027, 1, 5, 0)
    assert update_check.parse_version("2026.12.24.1") == (2026, 12, 24, 1)
    order = ["0.7.47", "2026.12.24", "2026.12.24.1", "2026.12.24.2", "2026.12.25", "2027.01.05", "2027.10.01"]
    parsed = [update_check.parse_version(v) for v in order]
    assert None not in parsed and parsed == sorted(parsed) and len(set(parsed)) == len(parsed)
    for bad in (
        "2026.12.24.0",
        "2026.12.24.01",
        "2026.12.24.100",
        "2026.13.10",
        "2026.02.30",
        "2026.00.10",
        "1999.12.31",
        "2026.12.24-rc1",
        "v2026.12.24 extra",
        "\u0662\u0660\u0662\u0666.12.24",
    ):
        assert update_check.parse_version(bad) is None, bad


@pytest.mark.parametrize("tag", ["v2099.01.05", "v2099.12.24.1", "v2099.12.05", "v2099.09.30.2"])
async def test_a_dated_release_with_leading_zeros_or_a_second_one_that_day_is_announced(tag: str) -> None:
    await update_check.UpdateChecker(True, http=_github(_release(tag))).check_once()
    assert update_check.newer() == {"version": tag[1:], "url": f"{update_check.RELEASES_PAGE}/tag/{tag}"}
    assert update_check.last["error"] is None


async def test_a_newer_release_is_found_with_an_anonymous_request() -> None:
    seen: list[httpx.Request] = []
    checker = update_check.UpdateChecker(True, http=_github(_release(f"v{NEWER}"), seen=seen))
    await checker.check_once()
    assert update_check.newer() == {"version": NEWER, "url": f"{update_check.RELEASES_PAGE}/tag/v{NEWER}"}
    (req,) = seen
    assert str(req.url) == update_check.LATEST_API
    assert "authorization" not in req.headers and "cookie" not in req.headers
    assert req.headers["user-agent"].startswith(f"mtg-assistant-gateway/{__version__}")
    assert update_check.status()["update_available"] is True


@pytest.mark.parametrize(
    "answer",
    [
        _release(f"v{__version__}"),  # the same version
        _release("v0.0.1"),  # older
        _release(f"v{NEWER}", prerelease=True),
        _release(f"v{NEWER}", draft=True),
        _release("nightly"),
    ],
)
async def test_only_a_newer_plain_release_counts(answer: dict) -> None:
    checker = update_check.UpdateChecker(True, http=_github(answer))
    try:
        await checker.check_once()
    except ValueError:
        pass
    assert update_check.newer() is None


async def test_a_link_elsewhere_is_replaced_by_the_project_releases_page() -> None:
    answer = _release(f"v{NEWER}", html_url="https://evil.example/download")
    await update_check.UpdateChecker(True, http=_github(answer)).check_once()
    assert update_check.newer() == {"version": NEWER, "url": update_check.RELEASES_PAGE}


async def test_a_failed_lookup_is_reported_and_retried(monkeypatch) -> None:
    checker = update_check.UpdateChecker(True, http=_github({"message": "rate limited"}, status=403))
    delays: list[float] = []

    async def fake_sleep(d: float) -> None:
        delays.append(d)
        if len(delays) > 2:
            raise RuntimeError("stop")

    monkeypatch.setattr(update_check.asyncio, "sleep", fake_sleep)
    with pytest.raises(RuntimeError):
        await checker.loop()
    assert delays == [update_check.FIRST_DELAY, update_check.RETRY, update_check.RETRY]
    assert update_check.last["error"] == "GitHub answered HTTP 403"
    assert update_check.newer() is None


def test_the_off_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_settings(tmp_path).update_check is False  # the test harness never asks GitHub
    _env(tmp_path, monkeypatch)
    assert load_settings().update_check is True
    monkeypatch.setenv("MTG_UPDATE_CHECK", "false")
    assert load_settings().update_check is False
    update_check.UpdateChecker(False)
    update_check.last.update(latest=NEWER)
    assert update_check.newer() is None and update_check.status() == {"running": __version__, "check": "off"}


@pytest.fixture
async def gw(tmp_path: Path, idp: FakeIdP):
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(_with_admin(Harness(settings, idp))) as h:
        yield h


async def test_admins_see_the_notice_and_the_steps_members_do_not(gw: Harness) -> None:
    update_check.UpdateChecker(True)
    page = update_check.RELEASES_PAGE
    update_check.last.update(at=1_800_000_000, ok=True, latest=NEWER, url=page, error=None)
    b = await admin_browser(gw)
    try:
        r = await b.http.get("/decks", headers=NAVIGATE)
        assert f"Gateway {NEWER} is available" in r.text and "/admin#updates" in r.text
        r = await b.http.get("/admin", headers=NAVIGATE)
        assert "id='updates'" in r.text and f"Version {NEWER} is available" in r.text
        assert f"MTG_TAG={NEWER}" in r.text and "docker compose pull" in r.text and "Re-pull" in r.text
        assert f"Gateway {NEWER} is available" not in r.text  # the card, not the banner as well
        o = (await b.http.get("/api/v1/admin/overview")).json()
        assert o["system"]["updates"]["latest"] == NEWER and o["system"]["updates"]["update_available"]
    finally:
        await b.http.aclose()

    gw.idp.user = {"sub": "user-2", "email": "u2@example.test", "name": "u2", "groups": ["mtg-users"]}
    m = Browser(gw)
    await m.login("/decks")
    try:
        r = await m.http.get("/decks", headers=NAVIGATE)
        assert r.status_code == 200 and "is available" not in r.text and NEWER not in r.text
    finally:
        await m.http.aclose()
    json.dumps(update_check.status())  # the API answer stays JSON


@pytest.mark.parametrize(
    ("running", "tag", "found"),
    [
        ("2026.12.24", "v2026.12.24.1", True),
        ("2026.12.24.1", "v2026.12.24", False),
        ("2026.12.24.1", "v2026.12.25", True),
        ("2026.12.31", "v2027.01.05", True),
        ("0.7.47", "v2026.12.24", True),
    ],
)
async def test_a_release_later_the_same_day_or_in_a_new_year_counts(
    monkeypatch: pytest.MonkeyPatch, running: str, tag: str, found: bool
) -> None:
    monkeypatch.setattr(update_check, "__version__", running)
    await update_check.UpdateChecker(True, http=_github(_release(tag))).check_once()
    assert (update_check.newer() is not None) is found
