from __future__ import annotations

import io
import json

import pytest

from mtg_gateway.cards import card_html

from .test_card_dark_browser import STILL
from .test_cards_browser import DECK, MY_DECKS, PRINTINGS, SCAN, SEARCH, STATS, _calls, _open, _route
from .test_kept_printings_card_bridge_browser import browser, page  # noqa: F401
from .test_track_a_cards_browser import DONE, WAITING, WAITING_META, _tool_calls
from .test_track_a_cards_browser import _open as _open_hosted
from .waits import expect, frame, poll, sized

pytest.importorskip("playwright")

BOX = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"


def _said(place) -> str:
    return place.inner_text().replace("\xa0", " ").replace("\u2060", "")


def _big(card, scale: float = 2) -> None:
    card.locator("html").evaluate(sized(f"e => {{ e.style.fontSize = '{scale * 100}%'; }}"))


def _printings(page, printings: dict = PRINTINGS, width: int = 600):  # noqa: F811
    _route(page, printings=printings)
    head = {"ok": True, "oracle_id": "o-1", "name": "Sol Ring", "total_cards": len(printings["cards"])}
    link = {"_meta": {"mtg/card": {"link": "https://mtg.test/cards/data/x"}}}
    card = _open(page, "printings-card", {"structuredContent": head, **link}, width=width)
    card.locator(".tile").first.wait_for()
    return card


def _compare(page, width: int = 600, **more):  # noqa: F811
    result = {
        "ok": True,
        "added": [{"name": "Cultivate", "quantity": 1}, {"name": "Island", "quantity": 3}],
        "removed": [{"name": "Acidic Slime", "quantity": 1}],
        "changed": [{"name": "Opt", "before": 1, "after": 2}, {"name": "Forest", "before": 9, "after": 7}],
        "summary": {
            "before_size": 1,
            "after_size": 1000,
            "cut": 1,
            "added": 1,
            "kept": 1200,
            "basic_land_changes": [
                {"name": "Forest", "before": 9, "after": 7},
                {"name": "Island", "before": 0, "after": 3},
            ],
        },
        "a": {"name": "First deck"},
        "b": {"name": "Second deck"},
        "stats_delta": {"price_total": 1412.5},
        **more,
    }
    card = _open(page, "compare-card", {"structuredContent": result}, width=width)
    card.locator("#tabs button").first.wait_for()
    return card


@pytest.mark.parametrize("scale", [1, 2])
def test_f232_the_fade_at_a_chip_rows_end_is_at_most_24_px(page, scale: int) -> None:  # noqa: F811
    card = _compare(page, width=320)
    _big(card, scale)
    chips = card.locator("#tabs.more-end")
    chips.wait_for()
    faded = chips.evaluate(
        """e => {
          const probe = document.createElement('div');
          const all = [...document.styleSheets[0].cssRules];
          const css = all.find(r => r.selectorText === '.chips.more-end').style;
          const size = /100% - (min\\([^)]*\\)|[\\d.]+rem)/.exec(css.maskImage || css.webkitMaskImage)[1];
          probe.style.width = size; document.body.append(probe);
          const w = probe.getBoundingClientRect().width; probe.remove(); return w;
        }"""
    )
    assert 12 <= faded <= 24, faded


def test_f233_a_basic_land_only_one_deck_has_is_not_under_in_both(page) -> None:  # noqa: F811
    card = _compare(page)
    seen = {}
    for tab in card.locator("#tabs button").all():
        tab.click()
        seen[_said(card.locator("#tabs button[aria-pressed=true]"))] = [
            _said(n) for n in card.locator("#list .row").all()
        ]
    assert [k.split("(")[0].strip() for k in seen] == [
        "In A only",
        "In B only",
        "In both, count changed",
        "Basic lands",
    ], seen
    both, basics = list(seen.values())[2:]
    assert [r.split("\n")[0] for r in both] == ["Opt"], both
    assert [r.split("\n")[0] for r in basics] == ["Forest", "Island"], basics
    assert "0 → 3" in basics[1]


def test_f234_a_late_rules_text_never_stands_under_another_card(page) -> None:  # noqa: F811
    asked: list = []
    _route(page, deck=DECK)
    page.unroute("https://api.scryfall.com/**")
    page.route(
        "https://api.scryfall.com/**",
        lambda r: r.abort() if "format=image" in r.request.url else asked.append(r),
    )
    result = {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"deck": DECK}}}
    card = _open(page, "deck-card", result)

    def answer(route, name: str) -> None:
        body = {"object": "card", "name": name, "type_line": "Card", "oracle_text": f"Text of {name}"}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    card.locator(".cardrow", has_text="Aesi").click()
    poll(page, lambda: len(asked) == 1)
    card.locator("#close").click()
    card.locator(".cardrow", has_text="Sol Ring").click()
    poll(page, lambda: len(asked) == 2)
    answer(asked[1], "Sol Ring")
    expect(card.locator("#dtext")).to_contain_text("Text of Sol Ring")
    with page.expect_response(lambda r: "u-aesi" in r.url):
        answer(asked[0], "Aesi")
    frame(page)
    assert "Text of Sol Ring" in _said(card.locator("#dtext"))
    card.locator("#close").click()
    card.locator(".cardrow", has_text="Aesi").click()
    expect(card.locator("#dtext")).to_contain_text("Text of Aesi")
    assert len(asked) == 2


def test_f235_the_plain_finish_is_called_normal(page) -> None:  # noqa: F811
    card = _printings(page)
    assert _said(card.locator("#finish button[data-finish=nonfoil]")) == "Normal"
    card.locator(".tile").first.click()
    assert "Normal" in _said(card.locator("#dcap"))
    assert "foil" not in _said(card.locator("#card")).replace("Foil", "").lower().replace("foil only", "")


def _ink(shot: bytes) -> int:
    from PIL import Image

    im = Image.open(io.BytesIO(shot)).convert("L")
    w, h = im.size
    middle = im.crop((30, 8, w - 6, h - 8))
    ground = middle.getpixel((middle.width - 1, 0))
    dark = [
        x
        for x in range(middle.width)
        for y in range(middle.height)
        if abs(middle.getpixel((x, y)) - ground) > 40
    ]
    return max(dark) - min(dark)


def test_f236_the_hint_of_the_filter_field_is_whole_where_it_is_shown(page) -> None:  # noqa: F811
    card = _printings(page, width=500)
    field = card.locator("#filter")
    page.frames[1].evaluate(STILL)
    whole = _ink(field.screenshot())
    cut = []
    for width in range(700, 881, 12):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        page.frames[1].evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        if field.get_attribute("placeholder") == "Filter by set name or code":
            got = _ink(field.screenshot())
            if got < whole - 2:
                cut.append((width, got, whole))
    assert not cut, cut


def _applying(page, *answers: dict):  # noqa: F811
    html = card_html("waiting-card").replace("4000", "60")
    running = {**DONE, "state": "applying", "applied": [], "not_sent": [], "summary": "0 of 2 sent."}
    card = _open_hosted(
        page,
        html,
        {"structuredContent": WAITING, "_meta": WAITING_META},
        {"confirm_waiting": running, "get_apply_result": answers[0]},
    )
    card.locator("#apply-all:enabled").click()
    card.locator("#go:enabled").click()
    return card


REFUSED = {"ok": False, "message": "Not now."}


def test_f237_the_waiting_card_asks_again_after_a_failed_read(page) -> None:  # noqa: F811
    card = _applying(page, REFUSED)
    expect(card.locator("#status")).to_contain_text("can't read how it is going")
    page.evaluate("(r) => { window.replies.get_apply_result = r; }", DONE)
    expect(card.locator("#status")).to_contain_text("Applied 1. 1 not sent.")
    assert "Applied" in _said(card.locator("#row-p1"))


def test_f237_the_waiting_card_keeps_asking_when_the_reads_keep_failing(page) -> None:  # noqa: F811
    card = _applying(page, REFUSED)
    expect(card.locator("#status")).to_contain_text("can't read how it is going")
    before = len(_tool_calls(page, "get_apply_result"))
    poll(page, lambda: len(_tool_calls(page, "get_apply_result")) > before + 3)
    expect(card.locator("#row-p1 .btns button").first).to_be_disabled()
    expect(card.locator("#actions a.link")).to_be_visible()


def test_f237_a_card_that_stops_asking_says_so_and_frees_its_buttons(page) -> None:  # noqa: F811
    html = card_html("waiting-card").replace("4000", "1")
    assert html.count("150") >= 1
    running = {**DONE, "state": "applying", "applied": [], "not_sent": [], "summary": "0 of 2 sent."}
    card = _open_hosted(
        page,
        html.replace("150", "3"),
        {"structuredContent": WAITING, "_meta": WAITING_META},
        {"confirm_waiting": running, "get_apply_result": running},
    )
    card.locator("#apply-all:enabled").click()
    card.locator("#go:enabled").click()
    expect(card.locator("#status")).to_contain_text("The Proposals page shows")
    expect(card.locator("#row-p1 .btns button").first).to_be_enabled()


def test_f241_the_scan_card_says_etched(page) -> None:  # noqa: F811
    _route(page)
    items = [{**SCAN["items"][0], "foil": True, "finish": f} for f in ("etched", "foil")]
    card = _open(page, "scan-card", {"structuredContent": {**SCAN, "items": items}})
    card.locator(".row").nth(1).wait_for()
    subs = [_said(s) for s in card.locator(".row .sub").all()]
    assert subs[0].endswith("etched") and "foil" not in subs[0], subs
    assert subs[1].endswith("foil") and "etched" not in subs[1], subs


def test_f243_status_labels_of_one_card_have_one_look(page) -> None:  # noqa: F811
    card = _open(page, "account-card", {"structuredContent": {"linked": False, "writes_enabled": True}})
    look = "e => { const s = getComputedStyle(e); return [s.fontSize, s.fontWeight]; }"
    card.locator("#facts .pill").nth(1).wait_for()
    looks = {tuple(e.evaluate(look)) for e in card.locator("#state, #facts .pill").all()}
    assert len(looks) == 1, looks


def test_f244_numbers_have_their_comma_and_the_sites_words(page) -> None:  # noqa: F811
    _route(page)
    card = _open(page, "deck-list-card", {"structuredContent": SEARCH})
    card.locator(".row").first.wait_for()
    assert _said(card.locator("#count")) == "About 1,000 decks"
    assert _said(card.locator("#summary")) == "Showing 1 of about 1,000"
    stats = {**STATS["stats"], "price_total": 1412.5}
    card = _open(page, "stats-card", {"structuredContent": {**STATS, "stats": stats}})
    card.locator("#facts li").first.wait_for()
    assert "$1,412.50" in _said(card.locator("#facts"))
    card = _open(page, "stats-card", {"structuredContent": {**STATS, "stats": {**stats, "priced_cards": 0}}})
    card.locator("#facts li").first.wait_for()
    assert "Not priced yet" in _said(card.locator("#facts")) and "unknown" not in _said(
        card.locator("#facts")
    )
    card = _compare(page)
    assert (
        "+$1,412.50" in _said(card.locator("#delta"))
        and "1,200 in both" in _said(card.locator("#count")).lower()
    )


ROWS = [
    {"name": n, "qty": q, "set": "cmm", "cn": "411", "uid": f"u-{n}", "mana": "{1}", "type": "Artifact"}
    for n, q in (("Sol Ring", 1), ("Aesi, Tyrant of Gyre Strait", 1), ("Ornithopter", 12))
]


@pytest.mark.parametrize("width", [320, 360, 412])
@pytest.mark.parametrize("kind", ["deck", "scan", "picker"])
def test_f245_a_row_has_one_arrangement_at_every_phone_width(page, kind: str, width: int) -> None:  # noqa: F811
    deck = {**DECK, "categories": [{"name": "Ramp", "count": 14, "in_deck": True, "cards": ROWS}]}
    _route(page, deck=deck)
    cards = [{**c, "collector_number": "411"} for c in ROWS]
    result, name = {
        "deck": ({"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"deck": deck}}}, "deck-card"),
        "scan": (
            {
                "structuredContent": {
                    **SCAN,
                    "items": [
                        {"quantity": c["qty"], "name": c["name"], "status": "exact", "card": c} for c in cards
                    ],
                }
            },
            "scan-card",
        ),
        "picker": (
            {
                "structuredContent": {
                    "ok": True,
                    "cards": [
                        {"quantity": c["qty"], "input_name": c["name"], "status": "exact", "card": c}
                        for c in cards
                    ],
                }
            },
            "picker-card",
        ),
    }[kind]
    card = _open(page, name, result, width=width)
    row = card.locator(".row:has(> .qty)")
    row.nth(2).wait_for()
    _big(card)
    page.frames[1].evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    for one in row.all():
        pic, name_, sub, qty, whole = (
            one.locator(s).first.evaluate(BOX) for s in (".pic", ".name", ".sub", ".qty", "xpath=.")
        )
        assert qty[2] >= whole[2] - 12 and qty[3] <= name_[1] + 1, (qty, name_, whole)
        assert abs(sub[0] - name_[0]) <= 1 and sub[1] >= name_[3] - 1, (sub, name_)
        assert pic[1] < qty[3] and qty[1] < pic[3], (pic, qty)


@pytest.mark.parametrize("width", [700, 860])
def test_f246_a_waiting_changes_text_keeps_its_width_when_the_text_grows(page, width: int) -> None:  # noqa: F811
    from .waits import resize

    resize(page, {"width": width, "height": 1200})
    long = "Add 1 Opt, take out 1 Island and change the count of 3 other cards in this deck"
    waiting = [{**x, "summary": long} for x in WAITING["waiting"]]
    card = _open_hosted(
        page,
        card_html("waiting-card").replace("<html", "<html style='font-size:200%'", 1),
        {"structuredContent": {**WAITING, "waiting": waiting}, "_meta": WAITING_META},
        {},
    )
    card.locator("#row-p1 button").first.wait_for()
    for row in card.locator(".wl li").all():
        what = row.locator(".what").evaluate(BOX)
        size = row.locator(".what").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        assert what[2] - what[0] >= min(15 * size, 0.55 * width), what


def test_f247_a_decks_link_stands_at_the_rows_end(page) -> None:  # noqa: F811
    _route(page)
    card = _open(page, "deck-list-card", {"structuredContent": MY_DECKS}, width=412)
    card.locator(".links a").first.wait_for()
    for row in card.locator(".row.deck").all():
        link, whole = row.locator(".links a").last.evaluate(BOX), row.evaluate(BOX)
        assert link[2] >= whole[2] - 11, (link, whole)


@pytest.mark.parametrize("width", [600, 640, 720, 800, 1000])
def test_f248_buttons_on_two_rows_fill_their_row(page, width: int) -> None:  # noqa: F811
    _route(page, deck=DECK)
    result = {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"deck": DECK}}}
    card = _open(page, "deck-card", result, width=width)
    card.locator("#actions a").nth(1).wait_for()
    _big(card)
    for grown in (1, 1.6):
        card.locator("#actions").evaluate(
            sized(
                "a => { for (const b of a.children) b.style.letterSpacing = '%s'; }"
                % ("" if grown == 1 else ".5em")
            )
        )
        card.locator("body").evaluate(f"b => {{ b.style.paddingBottom = '{grown * 10}px'; }}")
        frame(page)
        first, second = (b.evaluate(BOX) for b in card.locator("#actions a").all())
        whole = card.locator("#actions").evaluate(BOX)
        if second[1] >= first[3] - 1:
            assert all(abs(b[0] - whole[0]) <= 1 and abs(b[2] - whole[2]) <= 1 for b in (first, second)), (
                first,
                second,
            )
        else:
            assert second[2] >= whole[2] - 1 and first[0] >= whole[0] - 1


def test_f249_a_very_long_word_makes_the_title_smaller_before_it_splits(page) -> None:  # noqa: F811
    _route(page)
    seen = {}
    for name in ("Sol Ring", "Counterspellings", "Wandering-throughtheveryoldestarchives"):
        stats = {**STATS, "deck": {**STATS["deck"], "name": name}}
        card = _open(page, "stats-card", {"structuredContent": stats}, width=340)
        card.locator("#facts li").first.wait_for()
        _big(card)
        frame(page)
        seen[name] = card.locator("#title").evaluate(
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " const lines = new Set([...r.getClientRects()].map(q => Math.round(q.top))).size;"
            " return [parseFloat(getComputedStyle(e).fontSize) * e.currentCSSZoom, lines,"
            " parseFloat(getComputedStyle(document.body).fontSize)]; }"
        )
    assert seen["Sol Ring"][0] == 32, seen
    assert seen["Counterspellings"][1] == 1 and 28 <= seen["Counterspellings"][0] < 32, seen
    long = seen["Wandering-throughtheveryoldestarchives"]
    assert abs(long[0] - long[2]) < 0.1 and long[1] > 1, seen


def test_f250_one_card_is_never_called_cards(page) -> None:  # noqa: F811
    one = {**DECK, "card_count": 1, "side_count": 0}
    _route(page, deck=one)
    card = _open(page, "deck-card", {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"deck": one}}})
    card.locator("#actions a").first.wait_for()
    assert _said(card.locator("#count")).lower() == "1 card"
    card = _open(
        page,
        "deck-list-card",
        {"structuredContent": {**MY_DECKS, "decks": [{**MY_DECKS["decks"][0], "size": 1}]}},
    )
    card.locator(".row").first.wait_for()
    assert "1 card ·" in _said(card.locator(".row .sub"))
    stats = {**STATS, "stats": {**STATS["stats"], "card_count": 1}}
    card = _open(page, "stats-card", {"structuredContent": stats})
    card.locator("#facts li").first.wait_for()
    assert "1 card ·" in _said(card.locator("#summary"))
    card = _compare(page)
    assert "1 card" in _said(card.locator(".side").first) and "1 cards" not in _said(
        card.locator(".side").first
    )


def _picker(page, *rows: dict):  # noqa: F811
    _route(page)
    card = _open(page, "picker-card", {"structuredContent": {"ok": True, "cards": list(rows)}})
    card.locator(".row").first.wait_for()
    return card


SOL = {"name": "Sol Ring", "set": "cmm", "collector_number": "411", "scryfall_id": "s-1"}


def test_f251_the_picker_counts_copies(page) -> None:  # noqa: F811
    card = _picker(page, {"quantity": 4, "input_name": "Sol Ring", "status": "exact", "card": SOL})
    card.locator("#use").click()
    expect(card.locator("#status")).to_contain_text("4 cards confirmed")
    assert "4 " in _calls(page, "ui/update-model-context")[0]["params"]["content"][0]["text"]


def test_f252_a_row_nobody_looked_up_is_not_called_unrecognized(page) -> None:  # noqa: F811
    late = {"quantity": 1, "input_name": "Opt", "status": "deferred", "card": None}
    lost = {"quantity": 1, "input_name": "Zzyzx", "status": "not_found", "card": None}
    card = _picker(page, late)
    assert _said(card.locator("#note")) == "1 name was not looked up and is left out."
    card = _picker(page, late, late, lost)
    note = _said(card.locator("#note"))
    assert "1 name was not recognized" in note and "2 names were not looked up" in note
    items = [{**late, "name": "Opt"}, {**lost, "name": "Zzyzx"}]
    card = _open(page, "scan-card", {"structuredContent": {**SCAN, "items": items}})
    card.locator(".row").nth(1).wait_for()
    assert _said(card.locator("#summary")) == "2 cards, 1 not matched, 1 not looked up"


def test_f253_the_last_word_under_a_picture_never_stands_alone(page) -> None:  # noqa: F811
    finishes = (["foil"], ["etched"], ["nonfoil", "foil"], ["nonfoil", "etched"])
    cards = [
        {
            **PRINTINGS["cards"][0],
            "scryfall_id": f"s-{i}",
            "finishes": f,
            "lang": lang,
            "released_at": "2023-08-04",
        }
        for i, (f, lang) in enumerate((f, lang) for f in finishes for lang in ("en", "ja"))
    ]
    card = _printings(page, {**PRINTINGS, "cards": cards}, width=360)
    _big(card)
    for width in (320, 344, 360, 412, 480):
        page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
        page.frames[1].evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        alone = card.locator(".tile .cap").evaluate_all(
            """es => es.map(e => {
              const lines = [], walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let n;
              while ((n = walk.nextNode())) for (let i = 0; i < n.length; i++) {
                const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
                const q = r.getClientRects()[0]; if (!q) continue;
                const last = lines[lines.length - 1];
                if (last && Math.abs(last.top - q.top) < 6) last.text += n.data[i];
                else lines.push({top: q.top, text: n.data[i]});
              }
              return lines.map(l => l.text.trim());
            }).map(l => l.slice(1))
            .filter(l => l.length > 1 && l[l.length - 1].split(/[\\s\\u00a0]+/).length < 2)"""
        )
        assert not alone, (width, alone)


def test_f254_undone_has_no_check_mark_and_the_administrator_one_name(page) -> None:  # noqa: F811
    from .test_card_browser import PROPOSAL

    done = {**PROPOSAL, "state": "applied", "undone": True, "created_by": "admin"}
    card = _open_hosted(page, card_html("proposal-card"), {"structuredContent": done}, {})
    badge = card.locator("#state")
    expect(badge).to_contain_text("Undone")
    assert "M5 12l4 4L19 6" not in badge.inner_html()
    assert "ok" not in badge.get_attribute("class").split()
    assert "Proposed by the administrator" in _said(card.locator("#card"))
    first = {**DONE, "not_sent": []}
    replies = {"confirm_waiting": first, "undo_proposal": {"ok": True, "undone": True}}
    card = _open_hosted(
        page, card_html("waiting-card"), {"structuredContent": WAITING, "_meta": WAITING_META}, replies
    )
    card.locator("#apply-all:enabled").click()
    card.locator("#go:enabled").click()
    card.locator("#res-list button").click()
    mark = card.locator("#row-p1 .done", has_text="Undone")
    mark.wait_for()
    assert mark.get_attribute("class").split() == ["done"]


def test_f255_the_account_sample_has_every_text_the_real_answer_has() -> None:
    from mtg_gateway.app import ACCOUNT_STATUS_FIELDS

    from .ui_cards import CARDS, cases

    made = {c[0]: c[2]["structuredContent"] for c in cases() if c[1] == "account-card"}
    assert set(made) == {"account", "account-ready"} and set(made) <= set(CARDS)
    for shown in made.values():
        wanted = {"name", "gateway_version", *ACCOUNT_STATUS_FIELDS} - {"link_expires_at"}
        if not shown["linked"]:
            wanted.discard("archidekt_username")
        assert wanted <= set(shown), wanted - set(shown)
        assert shown["approval_mode_label"] not in ("manual", "semi", "auto")


@pytest.mark.parametrize("scale", [1, 2])
def test_f255_the_account_cards_rows_keep_their_words_whole(page, scale: int) -> None:  # noqa: F811
    from .ui_cards import cases

    ready = next(c for c in cases() if c[0] == "account-ready")
    card = _open(page, ready[1], ready[2], width=360)
    card.locator("#facts li").first.wait_for()
    _big(card, scale)
    broken = card.locator("#facts b").evaluate_all(
        """es => es.flatMap(e => {
          const out = [], walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); let n;
          while ((n = walk.nextNode())) for (const m of n.data.matchAll(/\\S+/g)) {
            const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
            const tops = new Set([...r.getClientRects()].map(q => Math.round(q.top)));
            const wide = document.createElement('span'); wide.textContent = m[0];
            wide.style.cssText = 'position:absolute;white-space:nowrap'; e.append(wide);
            const fits = wide.getBoundingClientRect().width <= e.parentElement.clientWidth - 20;
            wide.remove();
            if (fits && tops.size > 1) out.push(m[0]);
          }
          return out;
        })"""
    )
    assert broken == []


@pytest.mark.parametrize("mode", ["manual", "semi", "auto"])
def test_f255_the_account_card_speaks_to_the_member_not_to_the_assistant(page, mode: str) -> None:  # noqa: F811
    from .ui_cards import _account

    card = _open(page, "account-card", {"structuredContent": _account(mode, linked=True)}, width=360)
    card.locator("#facts li").first.wait_for()
    said = _said(card.locator("#note"))
    assert "your press" in said
    assert "assistant_may_apply" not in said and "the user" not in said and "You may apply" not in said
