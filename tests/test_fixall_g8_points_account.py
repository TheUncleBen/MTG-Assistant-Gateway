from __future__ import annotations

import html
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from mtg_gateway import (
    activity_view,
    admin,
    assistants,
    history_view,
    pages,
    report_view,
    settings_page,
    tool_labels,
    ui,
)

from .conftest import Harness
from .test_admin import NAVIGATE, admin_browser
from .test_admin import gw as gw
from .test_report_page import _page as report_html
from .test_ui_polish import STATIC

STATES = [
    {"state": "off", "cause": "no-token", "reason": "x"},
    {"state": "off", "cause": "no-group", "reason": "x"},
    {"state": "waiting", "first_after_seconds": 120},
    {"state": "ok", "at": 1_800_000_000, "removed": 0, "allowed": 1},
    {"state": "failed", "at": 1_800_000_000, "error": "x"},
    {"state": "not started"},
]


def _read(part: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", part).replace("\u00a0", "~").split()).replace("~", "\u00a0")


@pytest.mark.parametrize("status", STATES)
def test_every_state_of_the_system_card_starts_with_a_word_and_a_colon(status: dict) -> None:
    said = _read(str(admin._cleanup_text(status)))
    assert re.match(r"(Off|On|Working|Not working|Not started yet): \S", said), said


def test_a_part_that_never_ran_says_no_backup_yet_with_a_capital() -> None:
    assert _read(str(admin._before_upgrade_text({"folder": "/b", "copies": 0}))).startswith("No backup yet: ")


async def test_every_page_a_member_can_open_has_a_name_in_the_speed_card(gw: Harness) -> None:
    unnamed = []
    for route in gw.app.routes:
        path = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or ()) or "/api/" in path:
            continue
        name = tool_labels.page_name(path)
        if name == path and not re.search(r"\.\w+$|/static/|well-known|healthz|/late/|/count$|/mcp", path):
            unnamed.append(path)
    assert not unnamed


def test_a_page_without_a_name_is_told_by_its_address() -> None:
    assert tool_labels.page_name("/new/{thing}") == "/new/{thing}"
    assert tool_labels.page_name("/decks/{deck_id}/goldfish") == "Deck, Goldfish"


def test_a_chart_ends_in_its_first_and_last_day() -> None:
    chart = admin._spark({"2026-12-18": 1, "2026-12-19": 0, "2026-12-31": 4}, label="Tool calls")
    days = _read(chart.split("spark-days'>")[1])
    assert days.split(" ") == [ui.day_text("2026-12-18"), ui.day_text("2026-12-31")]


async def test_the_overview_shows_a_chart_of_errors_and_one_fact_a_line(gw: Harness) -> None:
    b = await admin_browser(gw)
    try:
        page = (await b.http.get("/admin", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    tiles = page.split("class='ui-widgets'", 1)[1].split("</section>", 1)[0].split("<div class='wdg")
    errors = next(t for t in tiles if "Errors, 30" in t)
    assert "class='spark'" in errors and "class='spark-days'" in errors
    system = next(t for t in tiles if ">System<" in t)
    facts = re.findall(r"<span class='tx'>(.*?)</span>", system.split("class='det'")[1])
    assert len(facts) >= 2 and not any(" · " in f for f in facts)


async def test_a_press_that_would_find_nobody_is_not_offered(gw: Harness) -> None:
    b = await admin_browser(gw)
    try:
        page = (await b.http.get("/admin/users", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    tiles = page.split("class='ui-widgets'", 1)[1].split("</section>", 1)[0].split("<div class='wdg")
    disabled = next(t for t in tiles if "chip=disabled" in t or ">Disabled" in t)
    assert "<span class='big'>0" in disabled and "class='go'" not in disabled


async def test_admin_activity_can_be_read_oldest_first(gw: Harness) -> None:
    for n in range(3):
        gw.db.audit("proposal_created", sub="user-1", detail={"n": n})
        gw.db._conn.execute(
            "UPDATE audit_log SET at = at - ? WHERE id = (SELECT max(id) FROM audit_log)", (90 - n,)
        )
    b = await admin_browser(gw)
    try:
        new = (await b.http.get("/admin/activity", headers=NAVIGATE)).text
        old = (await b.http.get("/admin/activity?order=old", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    assert "Show oldest first" in new and "Show newest first" in old
    assert "name='order' value='old'" in old and "name='order'" not in new
    times = re.findall(r"<time[^>]*datetime='([^']+)'", old.split("act-table")[-1])
    assert len(times) > 2 and times == sorted(times)


def test_the_two_history_switches_lead_with_the_same_kinds() -> None:
    assert activity_view.KINDS_ADMIN[:4] == ("all", "proposals", "signins", "reports")


def test_an_entry_under_its_day_gives_the_time_of_day() -> None:
    event = {"ts": 1_800_000_000, "type": "snapshot", "deck_id": "1", "deck_name": "D", "summary_html": ""}
    said = ui.when_at(event["ts"])
    assert "ago" not in said and "data-fmt='rel'" not in said and re.search(r"\d:\d\d", said)


@pytest.mark.parametrize("old", [False, True])
def test_history_turns_round_with_its_order(old: bool) -> None:
    snaps = [
        {
            "snapshot_id": f"s{n}",
            "deck_id": "1",
            "deck_name": "D",
            "taken_at": 1_800_000_000 + n,
            "card_count": n,
        }
        for n in range(1, 4)
    ]
    events = history_view.build_events([], snaps, [], csrf_input="", client_names={}, oldest_first=old)
    stamps = [e["ts"] for e in events]
    assert stamps == sorted(stamps, reverse=not old)
    assert "The deck as it stood" in str(events[0]) and "cards as the deck" not in str(events[0])


def test_both_places_offer_the_same_choice_of_approval_mode() -> None:
    from mtg_gateway import modes

    live = SimpleNamespace(get=lambda key: {"auto_apply_max_rows": 5, "auto_big_edit_rows": 20}[key])
    spec = settings_page.MANAGED_SETTINGS["approval_mode_default"]
    shown = settings_page._control(live, spec, "manual", locked=False, described="d")
    assert shown.count("<details class='mode-info'>") == len(modes.MODES)
    locked = settings_page._control(live, spec, "manual", locked=True, described="d")
    assert locked.count(" disabled") >= len(modes.MODES)


def test_a_version_in_a_setting_comes_with_its_day() -> None:
    source = " ".join(Path(settings_page.__file__).read_text("utf-8").replace('"', " ").split())
    assert source.count("version 0.7.29") == source.count(r"version 0.7.29 (Oct\u00a018,\u00a02026)") == 2


def test_unlinking_is_asked_in_the_same_words_everywhere() -> None:
    box = pages._unlink_box("")
    script = (STATIC / "admin.js").read_text("utf-8")
    assert "Unlink Archidekt?" in box and "can't be read here until you link it again" in _read(box)
    assert "Unlink and delete" not in box and "Unlink and delete" not in script
    said = html.unescape(_read(box))
    for part in ("deletes its copy of", "at once.", "on Archidekt they are not touched. Whether the session"):
        assert part in said and part in script, part
    mine = re.search(r'title: you \? "([^"]+)" : "Unlink.*?\? "([^"]+)"', script, re.S)
    assert mine and mine[1] == "Unlink Archidekt?" and mine[2] == pages.UNLINK_TEXT
    assert re.search(r'ok: "Unlink Archidekt", cancel: "Keep it"', script)
    assert "Keep it" in said and said.count("Unlink Archidekt") >= 2


def test_a_reports_kept_words() -> None:
    page = report_html()
    key = page.split("aria-label='Key numbers'>")[1].split("</section>")[0]
    tiles = key.split("<div class='wdg")[1:]
    assert all("class='go'" in t for t in tiles)
    valid = next(t for t in tiles if ">Validation<" in t)
    assert valid.startswith(" accent'")
    assert "class='ui-lbl orange'" in page.split("id='rv-valid'")[1]


def test_a_report_without_forge_says_so_in_plain_words() -> None:
    assert report_view.PREFLIGHT_ONLY == "Without the rules engine"
    assert "preflight" not in history_view.settings_text({"games": 300, "engines": []}).lower()
    assert "without the rules engine" in history_view.settings_text({"games": 300, "engines": []})


def test_the_plugin_names_a_report_without_forge_the_same_way() -> None:
    root = Path(__file__).resolve().parents[1] / "plugin/mtg-gateway/skills/mtg-gateway"
    for name in ("SKILL.md", "reference/tools.md"):
        said = " ".join((root / name).read_text("utf-8").split())
        assert "Preflight only" not in said and "Without the rules engine" in said, name


def test_no_text_calls_the_button_apply_all() -> None:
    root = Path(__file__).resolve().parents[1]
    wrong = [
        str(f.relative_to(root))
        for part, kind in (
            ("src/mtg_gateway", "*.py"),
            ("docs", "*.md"),
            ("plugin", "*.md"),
            (".", "README.md"),
        )
        for f in (root / part).glob("**/" + kind if part != "." else kind)
        if re.search(r"Apply\s+all\b", f.read_text("utf-8"))
        and f.name not in ("UI-STANDARD.md", "confirmcard.py")
    ]
    assert not wrong


def test_the_default_mode_has_the_picture_of_proposals() -> None:
    source = Path(assistants.__file__).read_text("utf-8")
    assert '_row("Default for new assistants", "proposals"' in source


@pytest.mark.parametrize("order", ["", "old"])
@pytest.mark.parametrize("when", ["", "30d"])
async def test_history_loads_every_change_once_when_it_was_applied_days_later(
    gw: Harness, order: str, when: str
) -> None:
    b = await admin_browser(gw)
    now, day = int(time.time()), 86400
    late = {7: 1, 40: 2, 90: 3, 125: 4}
    try:
        for n in range(130):
            pid = f"p{n:03d}"
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": "admin-1",
                    "kind": "edit",
                    "deck_id": "42",
                    "deck_name": "Late",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": now + 3600,
                    "created_by_client": "app-1",
                }
            )
            made = now - n * 3600 - (35 * day if n == 125 else 10 * day)
            gw.db._conn.execute(
                "UPDATE proposals SET state = 'applied', created_at = ?, applied_at = ? WHERE id = ?",
                (made, now - late[n] * day if n in late else made + 5, pid),
            )
        seen: list[str] = []
        for offset in range(0, 150, 25):
            page = await b.http.get(
                f"/history?type=changes&order={order}&when={when}&offset={offset}", headers=NAVIGATE
            )
            seen += re.findall(r"<div class='tr[^>]*>.*?open=p-(p\d+)", page.text.split("<main")[1], re.S)
            assert re.search(r"Changes <span class='n'>130<", page.text)
    finally:
        await b.aclose()
    first = sorted(range(130), key=lambda n: -late[n] if n in late else -100 - n, reverse=True)
    want = [f"p{n:03d}" for n in (first if not order else first[::-1])]
    assert len(set(seen)) == 130
    assert seen == want


def test_a_dot_stands_inside_its_label() -> None:
    model = report_html().split("id='rv-model'")[1]
    assert len(re.findall(r"<span class='nm'><i class='dot \w'></i><span>", model)) == 3


@pytest.mark.parametrize(
    ("why", "opening"),
    [
        ("The deck or the gateway changed since this was made. X", "would no longer do what was reviewed"),
        ("The gateway was updated since this was made. X", "would no longer do what was reviewed"),
        ("Two cards are gone.", "the deck changed after this change was made"),
        ("", "the deck changed after this change was made"),
    ],
)
def test_a_change_held_by_an_update_does_not_blame_the_deck(why: str, opening: str) -> None:
    assert opening in pages.out_of_date_words({"status_reason": why})


def test_an_undo_with_nothing_to_do_still_shows_the_notes_of_cards() -> None:
    look = {
        "deck_name": "D",
        "nothing": True,
        "rows": [{"kind": "card_note", "text": "Note of Sol Ring"}],
    }
    shown = _read(pages._undo_body(look, None, "", [], 0))
    assert "There is nothing to undo." in shown and "Note of Sol Ring" in shown


def test_a_deck_list_is_two_words_where_a_person_reads_it() -> None:
    root = Path(ui.__file__).parent
    for name in ("forge.py", "reports.py", "companion_history.py", "report_view.py", "reports_page.py"):
        source = (root / name).read_text("utf-8")
        assert not re.search(r"(Decklist could|(Paste a|[Tt]he) decklist (to test|was))", source), name
    said = [w for words in tool_labels.TOOLS.values() for w in words if "decklist" in w.lower()]
    assert not said
    assert tool_labels.TOOLS["precon_decklist"].name == "A precon's deck list"
    for name in ("guide.py", "deckpage.py", "tools_decks.py"):
        assert not re.search(r"([Pp]lain|a pasted) decklist(?! \{)", (root / name).read_text("utf-8")), name


async def test_the_last_restore_of_history_is_the_one_applied_last(gw: Harness) -> None:
    b = await admin_browser(gw)
    now, day = int(time.time()), 86400
    try:
        for pid, made, applied in (("early", 9, 1), ("later", 5, 5)):
            gw.db.save_proposal(
                {
                    "id": pid,
                    "owner_sub": "admin-1",
                    "kind": "restore",
                    "deck_id": "42",
                    "deck_name": "Late",
                    "baseline_fingerprint": "f",
                    "changes": [],
                    "diff_text": "+1 Sol Ring",
                    "expires_at": now + 3600,
                    "created_by_client": "app-1",
                }
            )
            gw.db._conn.execute(
                "UPDATE proposals SET state = 'applied', created_at = ?, applied_at = ? WHERE id = ?",
                (now - made * day, now - applied * day, pid),
            )
        page = (await b.http.get("/history", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    tile = next(t for t in page.split("<div class='wdg")[1:] if "Last restore" in t)
    assert "/proposals/early" in tile and "/proposals/later" not in tile.split("hy-table")[0]


async def test_every_tile_of_metrics_has_its_line_when_nothing_was_counted(gw: Harness) -> None:
    b = await admin_browser(gw)
    try:
        page = (await b.http.get("/admin/metrics", headers=NAVIGATE)).text
    finally:
        await b.aclose()
    assert "<span class='tx'>No tool calls</span>" in page and "<span class='tx'>No errors</span>" in page
    assert "<span class='tx'></span>" not in page
