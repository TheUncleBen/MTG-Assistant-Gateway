from __future__ import annotations

import html
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from mtg_gateway import report_page as rp
from mtg_gateway import report_view as rv

from .test_report_view import GOLDFISH, GOLDFISH_PRECON, VALIDATION_ISSUES, report

COMMA = "Ajani, Caller of the Pride"
SVG = "{http://www.w3.org/2000/svg}"


def _model(*approx: dict[str, Any], **extra: Any) -> str:
    honesty = {"out_of_scope": [], "unrecognized": [], "low_impact": [], "approximations": list(approx)}
    return rp.model_section_html({"deck_size": 100, "honesty": honesty, **extra})


def test_a_card_name_with_a_comma_the_deck_holds_stays_one_card_in_a_shortcut() -> None:
    shortcut = {"kind": "any-color", "label": "Any colour", "cards": f"{COMMA}, Opt"}
    page = _model(shortcut, quantities={COMMA.casefold(): 1, "opt": 1})
    assert f"data-card='{html.escape(COMMA)}'" in page and "data-card='Opt'" in page
    assert "data-card='Ajani'" not in page


def test_a_shortcut_nobody_listed_reads_as_a_small_effect_either_way() -> None:
    shortcut = {"kind": "brand-new-kind", "label": "Something new", "cards": "Opt"}
    honesty = {"unrecognized": [], "out_of_scope": [], "low_impact": [], "approximations": [shortcut]}
    for page in (_model(shortcut), rv.honesty_html({"deck_size": 100, "honesty": honesty})):
        assert rv.PUSH_WORDS["either"][0] in page
        assert rv.PUSH_WORDS["low"][0] not in page and rv.PUSH_WORDS["high"][0] not in page


def test_a_pointer_meant_for_an_assistant_is_dropped_from_a_persons_words() -> None:
    assert rv.plain_words("Read the numbers (get_deck_report) first.") == "Read the numbers first."


def test_a_caller_marking_up_a_kept_parse_never_changes_the_next_callers_copy() -> None:
    block = {"tool": "goldfish_run", "ok": True, "text": GOLDFISH + "\nkept copy check\n"}
    rv.parse_goldfish(block)
    second = rv.parse_goldfish(block)
    second["honesty"]["unrecognized"][0]["name"] = "Scratch"
    assert rv.parse_goldfish(block)["honesty"]["unrecognized"][0]["name"] != "Scratch"


def test_trend_numbers_never_come_from_a_failed_simulation() -> None:
    good = rv.speed_numbers({"ok": True, "text": GOLDFISH_PRECON})
    failed = rv.speed_numbers({"ok": False, "text": GOLDFISH_PRECON})
    assert good["kill_pct"] is not None
    assert failed == dict.fromkeys(good)


def _labels(svg: str, cls: str) -> tuple[ET.Element, list[ET.Element]]:
    root = ET.fromstring(svg.split("<ul")[0])
    found = [t for t in root.iter(f"{SVG}text") if t.get("class") == cls]
    assert found
    return root, found


def _lines_chart() -> str:
    return rv.svg_lines([("Kill", [0.1 * i for i in range(10)])], turns=10, label="Kill")


def test_a_percent_label_stays_centred_on_its_gridline_at_any_text_size() -> None:
    root, labels = _labels(_lines_chart(), "y")
    grid = {line.get("y1") for line in root.iter(f"{SVG}line") if line.get("class") == "grid"}
    for t in labels:
        assert t.get("y") in grid
        assert t.get("dominant-baseline") in ("central", "middle"), t.text


def test_the_end_turn_labels_grow_inwards_clear_of_the_chart_edge_and_the_0_percent_label() -> None:
    root, labels = _labels(_lines_chart(), "x")
    axis = next(line for line in root.iter(f"{SVG}line") if line.get("class") == "axis")
    first, last = labels[0], labels[-1]
    assert float(first.get("x", "0")) >= float(axis.get("x1", "0")) + 14
    assert float(last.get("x", "0")) == float(axis.get("x2", "0"))
    assert (first.get("text-anchor"), last.get("text-anchor")) == ("middle", "middle")


@pytest.mark.parametrize("chart", ["lines", "columns"])
def test_a_label_under_the_axis_hangs_below_it_at_any_text_size(chart: str) -> None:
    svg = _lines_chart() if chart == "lines" else rv.svg_columns([("T4", 3.0), ("T5", 5.0)], label="Cast")
    root, labels = _labels(svg, "x")
    axis = next(line for line in root.iter(f"{SVG}line") if line.get("class") == "axis")
    for t in labels:
        assert float(t.get("y", "0")) > float(axis.get("y1", "0"))
        assert t.get("dominant-baseline") in ("text-before-edge", "hanging")


def test_a_commanders_row_says_commander_because_it_is_never_drawn() -> None:
    cards = [{"name": "Boss", "commander": True, "drawn": 0.0}, {"name": "Opt", "drawn": 0.2}]
    honesty = {"unrecognized": cards, "out_of_scope": [], "low_impact": []}
    page = rv.honesty_html({"deck_size": 100, "honesty": honesty})
    boss, opt = (row.split("</li>")[0] for row in page.split("<li class='ui-tag'>")[1:3])
    assert "commander" in boss and "drawn" not in boss
    assert "drawn 20%" in opt


@pytest.mark.parametrize("state", ["queued", "running", "failed", "skipped", "done"])
def test_what_forge_makes_up_for_is_said_only_once_its_solo_test_finished(state: str) -> None:
    page = html.unescape(rv.report_body_html(report(forge_solo={"state": state})))
    assert (rv.UNMODELED_FORGE_TEXT in page) is (state == "done")


def test_the_download_lists_every_left_out_card_on_its_own_line_so_comma_names_stay_whole() -> None:
    g = rv.parse_goldfish({"ok": True, "text": GOLDFISH})
    names = [rv.front_face(c["name"]) for grp in g["honesty"]["out_of_scope"] for c in grp["cards"]]
    lines = rv.report_markdown(report()).split("\n")
    for name in names:
        assert f"  - {name}" in lines, name


@pytest.mark.parametrize(("price", "said"), [(0, False), (0.0, False), (12.5, True)])
def test_the_download_never_calls_a_deck_with_no_prices_read_free(price: float, said: bool) -> None:
    md = rv.report_markdown(report(stats={"card_count": 100, "price_total": price}))
    assert ("Price:" in md) is said


def test_the_download_ends_with_the_research_services_raw_output_after_the_tested_list() -> None:
    md = rv.report_markdown(report(validation=VALIDATION_ISSUES, tested_list="1 Opt"))
    headings = [line for line in md.split("\n") if line.startswith("## ")]
    assert f"## {rv.TESTED_HEADING}" in headings
    assert headings[-1] == f"## {rv.RAW_HEADING}"


def test_backticks_inside_the_tested_list_never_close_its_block_in_the_download() -> None:
    run = "`" * 7
    md = rv.report_markdown(report(tested_list=f"1 Opt\n{run}\n## Not a heading"))
    lines = md.split(f"## {rv.TESTED_HEADING}")[1].split("\n")
    opening = next(line for line in lines if line.startswith("`"))
    fence = opening.removesuffix("text")
    assert len(fence) > len(run)
    body = lines[lines.index(opening) + 1 :]
    assert body.index(fence) > body.index("## Not a heading")


@pytest.mark.parametrize(("until", "known"), [(4, False), (5, True), (10, True)])
def test_a_run_too_short_to_reach_turn_five_compares_no_turn_five_land_drops(until: int, known: bool) -> None:
    text = GOLDFISH_PRECON.replace("through turn 10", f"through turn {until}").replace(
        '"until_turn": 10', f'"until_turn": {until}'
    )
    block = {"ok": True, "text": text}
    assert rv.parse_goldfish(block)["until_turn"] == until
    assert (rv.compared_numbers(block)["on_curve_pct"] is not None) is known
