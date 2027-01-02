from __future__ import annotations

import html
import io
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from mtg_gateway import (
    account_hub,
    activity_view,
    admin,
    assistants,
    card_models_view,
    history_view,
    localday,
    pages,
    profile,
    profile_page,
    proposals_view,
    reports_page,
    settings_page,
    theme,
    timing,
)
from mtg_gateway import report_page as rp
from mtg_gateway import report_view as rv

from .conftest import FakeIdP, Harness, make_settings, running
from .test_admin import _with_admin
from .test_admin_pages import seed
from .test_report_view import GOLDFISH, report

SOURCE = Path(pages.__file__).parent
DAY = 86400


def text_of(page: str) -> str:
    page = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(page)).replace("\u00a0", " ").split())


@pytest.fixture
async def gw(tmp_path: Path, idp: FakeIdP):
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(_with_admin(Harness(settings, idp))) as h:
        seed(h)
        yield h


@pytest.mark.parametrize("when", ["7", "30"])
def test_reports_and_history_count_the_same_days(when: str) -> None:
    now = datetime(2026, 11, 20, 15, 30, tzinfo=UTC).timestamp()
    since = reports_page._since(when, now)
    assert since == history_view.when_since(f"{when}d", now=int(now))
    assert since == localday.day_start(now, int(when) - 1)
    assert now - since < int(when) * DAY


def speed(**route: Any) -> dict[str, Any]:
    row = {
        "route": "/admin",
        "views": 4,
        "p95": 0.04,
        "max": 1.7,
        "pacer": 0.0,
        "archidekt": 0.0,
        "idp": 0.0,
        "mean": 0.3,
        "failures": 0,
    }
    return {
        "since": time.time(),
        "views": 1003,
        "slow": 0,
        "pacer": 0.0,
        "archidekt": 0.0,
        "failures": 0,
        "idp": 0.0,
        "routes": [{**row, **route}],
    }


def test_the_speed_card_says_its_numbers_in_sentences() -> None:
    said = text_of(admin._speed_card(speed(views=40)))
    assert "1,003 views, none slower than 3 s" in said
    assert "95 of 100 views took at most 0.0 s, the slowest 1.7 s. The largest part: the gateway" in said
    assert "Identity provider:" not in said
    said = text_of(admin._speed_card({**speed(idp=0.9, mean=1.0), "slow": 2, "views": 1}))
    assert "1 view, 2 slower than 3 s" in said
    assert "The slowest took 1.7 s. Identity provider: 0.9 s on average. The largest part: asking the" in said


def test_a_page_seen_a_few_times_is_not_counted_in_hundreds() -> None:
    assert "It took 1.7 s." in text_of(admin._speed_card(speed(views=1)))
    few = text_of(admin._speed_card(speed(views=19)))
    assert "The slowest took 1.7 s." in few and "95 of 100" not in few
    assert "95 of 100" in text_of(admin._speed_card(speed(views=20)))


def test_the_largest_part_of_a_slow_page_is_really_the_largest() -> None:
    said = text_of(admin._speed_card(speed(mean=1.2, pacer=0.44, archidekt=0.46)))
    assert "The largest part: Archidekt answering slowly." in said
    said = text_of(admin._speed_card(speed(mean=3.0, pacer=0.6, archidekt=0.5)))
    assert "The largest part: the gateway itself." in said


@pytest.mark.parametrize("n", [1, 20, 21, 32, 100, 101])
def test_95_of_100_views_are_really_as_fast_as_said(n: int) -> None:
    log, now = timing.SpeedLog(), time.time()
    for i in range(n):
        log.add(timing.PageTime(now - 1, "/admin", float(i), 0.0, 0.0, 0, 200, 0.0))
    said = log.summary(now)["routes"][0]["p95"]
    assert sum(i <= said for i in range(n)) * 100 >= 95 * n
    assert sum(i <= said - 1 for i in range(n)) * 100 < 95 * n


@pytest.mark.parametrize("value, days", [("7d", 7), ("30d", 30)])
def test_every_list_of_the_last_days_counts_calendar_days(value: str, days: int) -> None:
    now = datetime(2026, 11, 20, 15, 30, tzinfo=UTC).timestamp()
    start = datetime(2026, 11, 21 - days, tzinfo=UTC) if days < 21 else datetime(2026, 10, 22, tzinfo=UTC)
    assert activity_view.time_since(value, now) == int(start.timestamp())
    assert activity_view.time_since("24h", now) == int(now) - DAY
    assert history_view.when_since(value, now=int(now)) == int(start.timestamp())
    for page in ("activity_view.py", "admin.py", "proposals_view.py"):
        assert "7 * 86400" not in (SOURCE / page).read_text()


def test_the_sentences_of_this_group_read_as_agreed() -> None:
    assert "prices from these two shops, in this order." in str(profile_page.PREF_ROWS)
    assert "first one first" not in (SOURCE / "profile_page.py").read_text()
    for name in ("pages.py", "profile_page.py"):
        assert "from just before" not in (SOURCE / name).read_text(), name
    helps = {key: words for key, (_name, words) in settings_page.TEXT.items()}
    assert "A member's own edits on the deck page count apart" in helps["snapshots_per_deck"]
    assert "The button \u201cPlay more games\u201d on a report adds this many again." in helps["forge_games"]
    assert dict(proposals_view.RISKS)["your_press"] == "Needs your press"
    assert dict(proposals_view.RISKS)["delete"] == "Deletes a deck"
    assert proposals_view.PRESS_FILTER[1] == "Needs your press or deletes a deck"
    assert any("your notification and view settings" in t[0].format(your="your") for t in pages.KEPT)


def test_an_assistants_waiting_changes_are_its_own_to_apply() -> None:
    a = assistants.Assistant("claude", "Claude", None, False, ["claude.ai"])
    for n, words in ((1, "1 waiting change."), (10, "10 waiting changes.")):
        body = assistants.confirm_box(a, "auto", n, "", open=True)
        assert f"The same goes for its {words}" in text_of(body)


def test_keeping_the_sessions_is_called_staying_signed_in() -> None:
    box = pages._signout_box("")
    assert "Stay signed in" in box and "Keep them" not in box


async def test_the_numbers_page_counts_names_and_a_card_model_says_never(gw: Harness) -> None:
    from .test_admin import NAVIGATE, admin_browser

    b = await admin_browser(gw)
    try:
        metrics = (await b.http.get("/admin/metrics", headers=NAVIGATE)).text
        models = (await b.http.get("/admin/models", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    assert "Names counted" in metrics and "Everything counted" not in metrics
    cells = re.findall(
        r"<span class='cel[^>]*data-l='Changed'.*?</span></span>|Changed</span>.{0,90}", models
    )
    assert cells and "Never" in models
    assert "Not changed" in models


def test_the_percent_bars_carry_their_sign() -> None:
    svg = rv.svg_columns([("T4", 37.0), ("T5", 52.4)], label="Cast", unit="%", digits=0)
    assert re.findall(r"<text class='v'[^>]*>([^<]+)</text>", svg) == ["37%", "52%"]
    assert ">2.5</text>" in rv.svg_columns([("T1", 2.5)], label="Mana")


@pytest.mark.parametrize("n,said", [(1, False), (reports_page.PAGE, False), (reports_page.PAGE + 1, True)])
def test_the_end_of_reports_is_named_only_after_more_than_one_page(n: int, said: bool) -> None:
    source = (SOURCE / "reports_page.py").read_text()
    line = next(x for x in source.splitlines() if "ui.all_shown(total" in x)
    shown = eval(line.split("=", 1)[1], {"ui": reports_page.ui, "total": n, "PAGE": reports_page.PAGE})
    assert bool(shown) is said


@pytest.mark.parametrize("kind", ["GIF", "TIFF", "EPS", "BMP"])
def test_only_picture_types_the_gateway_takes_are_tried(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    Image.new("RGB", (8, 8)).save(raw, kind)
    tried: list[Any] = []
    real = Image.open

    def opened(fp: Any, mode: str = "r", formats: Any = None) -> Any:
        tried.append(formats)
        return real(fp, mode, formats)

    monkeypatch.setattr(Image, "open", opened)
    with pytest.raises(Exception, match="not a picture the gateway can read"):
        profile._clean_avatar(raw.getvalue())
    assert tried == [profile.PICTURE_TYPES]


def test_one_picture_has_one_meaning_on_these_pages() -> None:
    door, eye, card = theme.icon("logout"), theme.icon("eye"), theme.icon("card")
    assert door in pages._signout_box("")
    for name in ("pages.py", "account_hub.py"):
        source = (SOURCE / name).read_text()
        assert "icon('x')}<span>Sign out" not in source and "icon('logout')}<span>Sign out" in source
    assert ("Sign out on all my devices…", "logout") == re.search(
        r'"(Sign out on all my devices…)",\s*"(\w+)"', (SOURCE / "pages.py").read_text()
    ).groups()
    models = card_models_view.page_html([{"card_name": "Opt", "model": {}, "added_at": 1}], csrf="")
    assert card + " Open card" in models and eye not in models
    assert history_view.KIND_LABELS["snapshot"][2] == "history"
    again = rp.run_again_html({**report(GOLDFISH), "deck_id": "42"}, "token")
    assert theme.icon("play") in again and theme.icon("stats") not in again
    script = (SOURCE / "static/admin.js").read_text()
    assert 'link("Open card", "card"' in script and '"eye"' not in script
    assert re.search(r'"Snapshots kept",\s*"history"', (SOURCE / "companion_history.py").read_text())
    assert 'ok: "Revoke tokens and sessions", icon: "lock"' in script
    assert account_hub.icon("logout") == door


async def test_the_words_of_the_boxes_and_menus_follow_the_agreed_ones(gw: Harness) -> None:
    source = {
        f: (SOURCE / f).read_text() for f in ("pages.py", "history_view.py", "admin.py", "profile_page.py")
    }
    assert "Forget my view choices?" in source["pages.py"]
    assert "Open the change after it" in source["history_view.py"]
    assert (
        "It is removed from Reports, History and any deck trend it was part of." in source["history_view.py"]
    )
    assert "Remove the card model of “{card}”?" in source["admin.py"]
    box = text_of(profile_page.collection_visibility({"profile": {}}, "x", "sub", open_box=True))
    assert profile_page.icon("eye") not in profile_page.collection_visibility({"profile": {}}, "x", "sub")
    assert (
        "The setting you have now is kept under History. After saving, the gateway checks the result." in box
    )


def test_the_red_rows_of_a_members_menu_stand_together_at_the_end() -> None:
    js = (SOURCE / "static" / "admin.js").read_text()
    menu = js[js.index("function openUserMenu") : js.index("function ask(")]
    rows = re.findall(r'(?:item|link)\("([^"]+)"', menu)
    assert rows[:2] == ["Enable", "Activity"]
    assert [x for x in rows[2:] if x.endswith("…")] == rows[2:]
    assert menu.count("danger: true") == len(rows) - 2


def test_the_time_filter_of_proposals_says_which_day_it_counts_by() -> None:
    assert [t for _v, t in proposals_view.WHENS] == [
        "Any time",
        "Proposed today",
        "Proposed in 7 days",
        "Proposed in 30 days",
    ]
