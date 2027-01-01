from __future__ import annotations

import html
import io
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mtg_gateway import (
    account_hub,
    activity_view,
    alerts_page,
    card_models_view,
    db,
    deck_stats,
    history_view,
    localday,
    pages,
    profile,
    profile_page,
    reports_page,
    settings_page,
    ui,
)
from mtg_gateway import report_page as rp
from mtg_gateway import report_view as rv

from .conftest import COLLECTION, GATEWAY, FakeIdP, Harness, Stack, make_settings, running, stack_with
from .test_admin import NAVIGATE, _with_admin, admin_browser
from .test_admin_pages import MODEL, seed
from .test_browse_collection import linked
from .test_report_view import GOLDFISH, report

stack_options = stack_with(COLLECTION)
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


@pytest.fixture
async def admin(gw: Harness):
    b = await admin_browser(gw)

    async def get(path: str) -> str:
        r = await b.http.get(path, headers=NAVIGATE)
        assert r.status_code == 200, path
        return html.unescape(r.text)

    b.page = get
    yield b
    await b.aclose()


def events(h: Harness, rows: list[tuple[int, str | None, str]]) -> None:
    with h.db.tx() as c:
        c.execute("DELETE FROM audit_log")
        for at, sub, event in rows:
            c.execute(
                "INSERT INTO audit_log (at, sub, client_id, event, detail_json) VALUES (?, ?, NULL, ?, NULL)",
                (at, sub, event),
            )


def tile(page: str, name: str) -> str:
    return next(w for w in page.split("<div class='wdg")[1:] if f">{name}<" in w.replace("\u00a0", " "))


def test_what_is_kept_names_every_table_a_members_data_is_deleted_from() -> None:
    told = {table for _, tables in pages.KEPT for table in tables}
    assert {table for table, _ in db.MEMBER_TABLES} <= told
    assert "their alerts" in pages.kept_list("their") and "your alerts" in pages.DELETED_LIST


async def test_an_admins_delete_box_says_what_goes_and_what_stays(admin: Any) -> None:
    box = (await admin.page("/admin/users?open=user-2")).split("id='delete'", 1)[1]
    words = text_of(box[: box.index("Keep it")])
    assert "Delete the data of “bob”?" in words and "”'s" not in words
    assert pages.kept_list("their") in words and pages.LOG_STAYS in words
    assert "Nightly database backups keep a copy" in words or pages.backups_keep(None) == ""


@pytest.mark.parametrize("action", ["unlink", "enable", "revoke", "disable"])
async def test_a_second_press_on_a_members_button_says_nothing_changed(
    admin: Any, gw: Harness, action: str
) -> None:
    sub = {"unlink": "user-9", "enable": "user-9", "revoke": "user-9", "disable": "user-3"}[action]
    gw.db.revoke_all_for_user(sub)
    with gw.db.tx() as c:
        c.execute("DELETE FROM audit_log")
        c.execute("UPDATE users SET disabled_at = 1700000000 WHERE disabled_at IS NOT NULL")
    csrf = await admin.csrf(f"/admin/users?open={sub}")
    was = gw.db.get_user(sub)["disabled_at"]
    r = await admin.http.post(f"/admin/users/{sub}", data={"csrf": csrf, "action": action}, headers=NAVIGATE)
    assert r.status_code == 303 and r.headers["location"] == f"/admin/users?ok={action}_none"
    assert "Nothing was changed." in text_of(await admin.page(r.headers["location"]))
    left = gw.db._conn.execute("SELECT COUNT(*) FROM audit_log WHERE event LIKE 'admin_%'").fetchone()[0]
    assert left == 0 and gw.db.get_user(sub)["disabled_at"] == was


async def test_one_of_a_thing_is_told_in_the_singular(admin: Any, gw: Harness) -> None:
    with gw.db.tx() as c:
        c.execute("DELETE FROM tokens WHERE sub = 'user-9'")
        c.execute("DELETE FROM card_models")
    gw.db.put_card_model("opt", "Opt", MODEL, "user-2", int(time.time()) - 60)
    users, models = await admin.page("/admin/users"), await admin.page("/admin/models")
    assert re.search(r"1\s*<small>connection</small>", tile(users, "Assistants"))
    assert re.search(r"1\s*<small>model</small>", tile(models, "Added or changed in 7 days"))
    events(gw, [(int(time.time()) - 60, "user-2", "report_created")])
    activity = text_of(tile(await admin.page("/admin/activity"), "Last 24 hours"))
    assert "1 event" in activity and "1 events" not in activity


async def test_show_all_and_show_them_stand_only_where_they_do_something(admin: Any, gw: Harness) -> None:
    assert ">Show all<" not in tile(await admin.page("/admin/users"), "Members")
    assert ">Show all<" in tile(await admin.page("/admin/users?q=bob"), "Members")
    with gw.db.tx() as c:
        c.execute("DELETE FROM metrics")
        c.execute("DELETE FROM audit_log")
    page = await admin.page("/admin/metrics")
    assert "Show them" not in page.split("class='ui-widgets'")[1].split("</section>")[0]
    for path in ("/admin/activity", "/activity"):
        assert "Show them" not in await admin.page(path), path


async def test_the_admin_pages_use_one_word_for_one_thing(admin: Any) -> None:
    overview, models = await admin.page("/admin"), await admin.page("/admin/models")
    assert "Not configured" not in overview and "Not set up" in overview
    assert "every 10\u00a0minutes" in overview
    assert "added by" not in text_of(models) and "Added by" in text_of(models)


async def test_the_settings_say_true_things_in_whole_lines(admin: Any) -> None:
    page = await admin.page("/admin/settings")
    words = text_of(page)
    assert "All but one can only be set to ask less often" in words
    assert "These can only be set to ask" not in words
    assert "0 to 23." not in words and "“Play more games” on a report" in words
    assert "Oct\u00a018,\u00a02026" in page and "October 18, 2026" not in words
    assert "1,000,000" in words and "1000000" not in re.sub(r"(max|value)='[^']*'", "", words)
    assert "0\u00a0to\u00a023" in page


async def test_members_active_counts_the_same_members_twice(admin: Any, gw: Harness) -> None:
    now = int(time.time())
    gw.db.set_user_disabled("user-9", True)
    events(gw, [(now - 60, sub, "report_created") for sub in ("user-2", "user-3", "user-9", "admin-1")])
    words = text_of(tile(await admin.page("/admin/activity"), "Members active"))
    active, everyone = map(int, re.search(r"(\d+) of (\d+)", words).groups())
    assert active <= everyone == 2, words
    assert "carol" not in text_of(tile(await admin.page("/admin/activity"), "Members active"))


@pytest.mark.parametrize(
    "zone,hour,today", [("America/Los_Angeles", 1, "Dec\u00a019"), ("Pacific/Auckland", 20, "Dec\u00a021")]
)
async def test_the_last_bar_of_fourteen_days_is_today(gw: Harness, zone: str, hour: int, today: str) -> None:
    now = datetime(2026, 12, 20, hour, 30, tzinfo=UTC).timestamp()
    token = localday.set_zone(zone)
    try:
        events(gw, [(int(now) - 60, "user-2", "report_created")])
        page = activity_view.admin_body(gw.app.state.gateway, {}, head="", now=now)
        shown = tile(page, "Last 14 days")
        assert today in shown and re.search(r"oldest first: [0, ]+, 1'", shown)
        assert "1 event" in text_of(shown)
        assert localday.day_of(now)[-2:] == today[-2:]
    finally:
        localday.reset_zone(token)


async def test_an_event_without_an_app_says_so(admin: Any, gw: Harness) -> None:
    events(gw, [(int(time.time()) - 60, "user-2", "report_created")])
    page = await admin.page("/admin/activity")
    assert activity_view.OTHER_APP == "No app" and "aria-hidden='true'>–</span>" in page
    for word in ("other", "No+app"):
        assert "report_created" in await admin.page(f"/admin/activity?q={word}"), word


def made(at: float, ident: int) -> dict[str, Any]:
    return {
        "key": f"s-{ident}",
        "ts": int(at),
        "kind": "snapshot",
        "deck_id": "42",
        "deck_name": "Deck",
        "line": "Backup",
        "review": None,
        "backup": None,
        "app": None,
        "who": False,
        "action": "",
        "details": "",
        "panel_actions": [],
    }


def days_of(**kw: Any) -> list[str]:
    now = int(datetime(2026, 12, 20, 12, tzinfo=UTC).timestamp())
    rows = [made(now - 60 * i, i) for i in range(3)] + [made(now - DAY - 60 * i, 10 + i) for i in range(2)]
    page = history_view.events_html(rows, now=now, **kw)
    return [
        text_of("<i" + d.split("</div>")[0])
        for d in page.split("daygroup")[1:]
        if text_of("<i" + d.split("</div>")[0])
    ]


def test_a_cut_day_in_history_tells_no_number() -> None:
    whole = days_of()
    assert whole[0].endswith("· 3") and whole[1].endswith("· 2")
    more = days_of(more=True)
    assert more[0].endswith("· 3") and "·" not in more[1]
    later = days_of(query={"offset": 50})
    assert "·" not in later[0] and later[1].endswith("· 2")


def test_yesterday_is_the_day_before_when_the_clocks_change() -> None:
    token = localday.set_zone("America/New_York")
    try:
        now = int(datetime(2026, 3, 9, 4, 30, tzinfo=UTC).timestamp())
        page = history_view.events_html([made(now - 20 * 3600, 1)], now=now)
        assert "Yesterday" in text_of(page)
        early = history_view.events_html([made(now - 30 * 3600, 2)], now=now)
        assert "Yesterday" not in text_of(early)
    finally:
        localday.reset_zone(token)


def test_the_spoken_day_of_a_trend_is_the_members_day() -> None:
    token = localday.set_zone("America/Chicago")
    try:
        assert history_view._day(datetime(2026, 12, 20, 2, tzinfo=UTC).timestamp()).startswith("Dec\u00a019")
    finally:
        localday.reset_zone(token)
    assert history_view._trend_change(1.0, "%").endswith("1 percentage point")
    assert "points" not in history_view._trend_change(1.0, "%")


async def test_the_list_of_all_entries_tells_its_count(stack: Stack) -> None:
    b = await linked(stack)
    try:
        page = (await b.http.get("/history", headers=NAVIGATE)).text
        head = re.search(r"<h2[^>]*>All entries.*?</h2>.{0,200}", page, re.S)
        assert head and re.search(r"\d", text_of(head.group(0)))
    finally:
        await b.aclose()


def cut(fmt: str) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.effect_noise((300, 400), 60).convert("RGB").save(out, fmt)
    return out.getvalue()[: out.tell() // 2]


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
async def test_a_cut_off_profile_picture_is_refused_in_words(stack: Stack, fmt: str) -> None:
    b = await linked(stack)
    csrf = await b.csrf("/account/details")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=stack.h.app, raise_app_exceptions=False),
        base_url=GATEWAY,
        cookies=b.http.cookies,
    ) as http:
        r = await http.post(
            "/account/picture",
            data={"csrf": csrf},
            files={"picture": (f"half.{fmt.lower()}", cut(fmt), f"image/{fmt.lower()}")},
            headers={"Accept": "application/json"},
        )
    await b.aclose()
    assert r.status_code == 400 and "Use JPEG or PNG." in html.unescape(r.text)


@pytest.mark.parametrize("error", [OSError("x"), ValueError("x"), SyntaxError("x")])
def test_any_broken_picture_gets_the_sentence(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    from PIL import Image

    good = io.BytesIO()
    Image.new("RGB", (20, 20)).save(good, "PNG")

    def breaks(self: Any) -> None:
        raise error

    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.load", breaks)
    with pytest.raises(Exception, match="Use JPEG or PNG"):
        profile.clean_avatar(good.getvalue())


def test_the_profile_page_says_email_and_true_hints() -> None:
    source = (SOURCE / "profile_page.py").read_text(encoding="utf-8")
    assert "e-mail" not in source and "from just before" not in profile_page.HIST
    assert "Search unique printings" not in source
    assert "(scripting:none)" in source and profile_page.PROFILE_FORM_BYTES > 16_384


def test_the_empty_alerts_page_looks_like_every_empty_page() -> None:
    page = alerts_page.list_html([], filtered=False)
    assert "ui-empty" in page and "al-empty" not in page
    assert "al-empty" in alerts_page.list_html([], filtered=False, boxed=True)


@pytest.mark.parametrize("name", ["history_view.py", "report_page.py", "pages.py", "admin.py"])
def test_one_kind_of_apostrophe(name: str) -> None:
    assert not re.search(r"\w’\w", (SOURCE / name).read_text(encoding="utf-8"))


def test_the_revoke_box_reads_well() -> None:
    script = (SOURCE / "static" / "admin.js").read_text(encoding="utf-8")
    assert "is signed in is signed out" not in script and "is signed out of every browser and app" in script


LEAD = "Not found on Scryfall, so the solo test played without them: "
BOTH = ("Elbrus, the Binding Blade", "Enduring Angel")


def left_out(**over: Any) -> list[str]:
    line = next(x for x in GOLDFISH.splitlines() if "skipped:" in x)
    head = line[: line.index("skipped:") + len("skipped:")]
    text = GOLDFISH.replace(line, f"{head} {', '.join(BOTH)}")
    r = report(goldfish=text, **over)
    r["goldfish"] = {"tool": "goldfish_run", "ok": True, "text": text, **over.get("block", {})}
    r.pop("block", None)
    return [w for w in rv.report_sections(r)["goldfish"]["warnings"] if w.startswith(LEAD)]


def test_the_cards_a_test_left_out_are_told_as_validation_tells_them() -> None:
    assert left_out() == [f"{LEAD}Enduring Angel; Elbrus, the Binding Blade"]


def test_an_old_report_takes_the_names_from_its_own_list() -> None:
    listed = "1 Elbrus, the Binding Blade (DKA) 147\n1 Enduring Angel\n98 Plains"
    assert left_out(validation="", tested_list=listed) == [f"{LEAD}{BOTH[0]}; {BOTH[1]}"]


def test_a_card_models_day_is_in_words() -> None:
    at = datetime(2026, 9, 21, 12, tzinfo=UTC).timestamp()
    assert rv._kept_who({"changed_at": at}) in (
        "last changed Sep\u00a021",
        "last changed Sep\u00a021,\u00a02026",
    )
    assert rv._kept_who({}) == rv._kept_who({"changed_at": 0}) == ""


def test_the_group_that_never_mattered_counts_copies() -> None:
    r = report()
    names = rv.report_sections(r)["goldfish"]["honesty"]["low_impact"]
    name, total = names[0], len(names) + 3
    r["goldfish"] = {**r["goldfish"], "quantities": {name: 4}}
    page = text_of(rp.report_page_html(r))
    assert f"{rv.LOW_IMPACT_HEADING} {total} of the" in page and f"4× {name}" in page
    assert f"**{rv.LOW_IMPACT_HEADING}: {total} of the" in rv.report_markdown(r)


def since(now: float, before: float) -> str:
    def side(v: float) -> dict[str, Any]:
        return {"goldfish": {"v": v}, "report_id": "r0", "taken_at": 1}

    return rp.since_last_html(side(now), side(before))


@pytest.mark.parametrize(
    "now,before,words",
    [(45.4, 44.6, "45.4% was 44.6%"), (50.0, 40.0, "50% was 40%")],
)
def test_two_numbers_told_as_different_look_different(
    monkeypatch: pytest.MonkeyPatch, now: float, before: float, words: str
) -> None:
    key = next(k for k, _, unit, _ in rv.COMPARED if unit == "%")
    monkeypatch.setattr(rv, "compared_numbers", lambda g: {key: g["v"]})
    assert words in text_of(since(now, before))


def test_two_numbers_told_as_the_same_look_the_same(monkeypatch: pytest.MonkeyPatch) -> None:
    one, two = [k for k, _, unit, _ in rv.COMPARED if unit == "%"][:2]
    monkeypatch.setattr(rv, "compared_numbers", lambda g: {one: g["v"], two: 50 if g["v"] > 45.5 else 40})
    assert "45.6% was 45.4%" in text_of(since(45.6, 45.4))


def test_a_reports_words_with_one() -> None:
    r = report(status="complete")
    r["stats"] = {
        **r["stats"],
        "land_count": 1,
        "game_changers": ["Opt"],
        "price_total": 1.0,
        "card_count": 1,
    }
    words = text_of(rp.widgets_html(r, rv.report_sections(r)))
    assert "1 land " in words and "1 game changer" in words and "1 card" in words
    assert "1 lands" not in words and "1 game changers" not in words and "1 cards" not in words
    assert "Avg MV" not in words and "Average mana value" in words
    assert rp.forge_solo_heading({"result": {"games": 1}}).endswith("(1 game)")
    trend = {"deck_name": "D", "latest": 5.0, "previous": 6.0}
    assert "1 turn faster" in reports_page.decks_widget([{"deck_id": "1"}], [trend])


def test_a_report_says_that_custom_cards_are_not_played() -> None:
    r = report(status="complete")
    assert "not played" not in text_of(rp.widgets_html(r, rv.report_sections(r)))
    r["stats"] = {**r["stats"], "custom_cards_left_out": 3}
    said = "3 custom cards are not played"
    assert deck_stats.customs_not_played(r["stats"]) == said
    assert said in text_of(rp.widgets_html(r, rv.report_sections(r)))
    assert f"- {said}" in rv.report_markdown(r)


def test_the_picture_of_the_account_keeps_beside_the_name() -> None:
    assert "flex:1 1 9em" in json.dumps(vars(account_hub).get("CSS", "")) or "flex:1 1 9em" in (
        SOURCE / "account_hub.py"
    ).read_text(encoding="utf-8")


def test_one_text_on_the_sign_in_service() -> None:
    state = SimpleNamespace()
    assert "Your connected assistants stay connected." in pages.signed_out_text("idp", state)
    assert "your connected assistants were disconnected" in pages.signed_out_text("removed", state)


def test_a_restores_row_tells_its_time_as_every_page_does() -> None:
    row = {
        "kind": "restore",
        "taken": "2026-10-31 21:30 UTC",
        "taken_at": 1793482200,
        "changes": 3,
        "rows": 3,
    }
    assert "as the deck stood on <time datetime=" in pages._change_rows([row], "")[0]
    old = {k: v for k, v in row.items() if k != "taken_at"}
    assert "as the deck stood on 2026-10-31 21:30 UTC" in pages._change_rows([old], "")[0]


def test_a_button_that_waits_for_a_tick_names_the_tick() -> None:
    box = pages._delete_box("")
    assert "aria-describedby='delete-tick-why'" in box and "<span id='delete-tick-why'>Yes" in box


def test_a_switch_that_archidekt_did_not_confirm_says_so_on_every_profile_page() -> None:
    now = {"user": {"id": 1, "username": "alice"}}
    shown = profile_page.cards(now, "", ok="unconfirmed")
    for card in ("profile", "email", "defaults"):
        assert shown[card].count(ui.esc(profile_page.UNCONFIRMED)) == 1, card
    assert all(ui.esc(profile_page.UNCONFIRMED) not in v for v in profile_page.cards(now, "").values())


def test_the_lists_page_has_one_name() -> None:
    for name in ("pages.py", "account_hub.py"):
        source = (SOURCE / name).read_text(encoding="utf-8")
        assert "Binder › Lists" not in source and '_row("Lists"' not in source and "Archidekt lists" in source


def test_a_day_that_is_whole_tells_its_number_also_at_the_edge_of_a_part() -> None:
    now = int(datetime(2026, 12, 20, 12, tzinfo=UTC).timestamp())
    near = {"prev_ts": now + 60, "next_ts": now - DAY - 600}
    assert days_of(more=True, query={"offset": 50}, **near) == days_of(more=True, query={"offset": 50})
    far = {"prev_ts": now + DAY, "next_ts": now - 2 * DAY}
    assert days_of(more=True, query={"offset": 50}, **far) == days_of()


def test_games_and_copies_are_counted_in_the_singular() -> None:
    assert rv.solo_heading({"games": 1}) == "Quick solo test (1 game, no opponents)"
    assert "1 game, too few" in reports_page.won_cell({"win": {"rate": 0.0, "games": 1, "enough": False}})[0]


def test_the_settings_tell_each_range_once() -> None:
    texts = " ".join(text for _label, text in settings_page.TEXT.values())
    assert not re.search(r"\d+(\.\d+)? to \d|[Oo]ut of \d", texts)
    assert "“Watchlist and price features”" in texts


def test_what_cannot_work_without_scripts_is_not_shown() -> None:
    assert (
        "@media (scripting:none){ :is(.mm-item > .kebab,.mm-acts > button){display:none}"
        in card_models_view.CSS
    )
    assert "@media (scripting:none){ .rv-page :is(.copybtn" in rp.REPORT_PAGE_CSS
    assert "Card name|" not in card_models_view.page_html([], csrf="c")
