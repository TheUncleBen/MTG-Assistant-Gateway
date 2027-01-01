from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from mtg_gateway import decks, setup_hub

from .conftest import FakeIdP, Harness, make_settings, running, sse_json

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugin" / "mtg-gateway" / "skills" / "mtg-gateway"
CELL_END = re.compile(r"\|(?=(?:[^`]*`[^`]*`)*[^`]*$)")
WATCH = {"watch_card", "watch_deck", "unwatch"}


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


async def _tools(tmp_path: Path, idp: FakeIdP) -> dict[str, dict[str, Any]]:
    async with running(Harness(make_settings(tmp_path, watchlists_enabled=True), idp)) as h:
        client = await h.register()
        token = (await h.tokens_for(client))["access_token"]
        got = sse_json(await h.mcp(token, "tools/list"))["result"]["tools"]
    return {t["name"]: t for t in got}


async def test_the_reference_lists_every_argument_of_every_tool(tmp_path: Path, idp: FakeIdP) -> None:
    lines = (SKILL / "reference" / "tools.md").read_text(encoding="utf-8").splitlines()
    missing = {}
    for name, tool in (await _tools(tmp_path, idp)).items():
        rows = [x for x in lines if x.startswith("|") and f"`{name}`" in x.split("|")[1]]
        assert rows, name
        cells = [CELL_END.split(row) for row in rows]
        where = " ".join(rows if name == "propose_account_action" else [c[2] for c in cells])
        left = [a for a in tool["inputSchema"].get("properties", {}) if not re.search(rf"`{a}[`?:]", where)]
        if left:
            missing[name] = left
    assert not missing


def _named(text: str, start: str, end: str) -> set[str]:
    part = text[text.index(start) + len(start) :]
    return set(re.findall(r"`([a-z_]+)`", part[: part.index(end)]))


async def test_the_docs_name_the_tools_that_are_not_read_only(tmp_path: Path, idp: FakeIdP) -> None:
    tools = await _tools(tmp_path, idp)
    writes = {n for n, t in tools.items() if (t.get("annotations") or {}).get("readOnlyHint") is not True}
    assert WATCH < writes and "propose_account_action" not in writes
    connect, plugin = flat(ROOT / "docs" / "CONNECT.md"), flat(ROOT / "docs" / "PLUGIN.md")
    assert _named(connect, "The gateway marks every tool as read-only except", "Making a proposal") == writes
    assert _named(connect, "without asking (reported). Everything except", "only reads,") == writes
    assert _named(plugin, "The gateway marks every tool read-only except", "so proposing") == writes
    blocked = setup_hub.BLOCKED_TOOLS
    assert set(re.findall(r"`([a-z_]+)`", blocked)) - {"review_url"} == writes
    assert "Run deck report" not in blocked and "four" not in blocked


def test_the_reference_says_what_the_tools_do() -> None:
    tools, skill = flat(SKILL / "reference" / "tools.md"), flat(SKILL / "SKILL.md")
    for gone in (
        "There is no tool to delete a deck",
        "use the card's printed mana value",
        "sideboard lines are left out",
        "Custom-category settings, tags, cover and folder are not touched",
        "Watchlists are off unless",
        "and `finish` are read.",
        "at `b`'s counts",
        "only on the gateway's Account page",
    ):
        assert gone not in tools, gone
    assert "There is no tool to rename a folder" in tools
    assert "basic lands aside" in tools
    assert "adding more than 10 cards always waits" not in skill
    assert "`set_category` only" not in skill and "every action but `set_commander`" in skill
    assert "the settings of its custom categories stay" not in skill


SIDE = {
    "add": {"quantity": 1},
    "remove": {"quantity": 1},
    "set_quantity": {"quantity": 2},
    "set_category": {"category": "Maybeboard"},
    "set_commander": {},
    "set_finish": {"finish": "foil"},
    "set_printing": {"set_code": "cmm", "collector_number": "1"},
    "set_label": {"label": "Red"},
    "set_mana_value": {"mana_value": 3},
    "set_companion": {"companion": True},
    "set_back_face": {"back_face": True},
}


def test_the_reference_says_which_actions_take_the_side_zone() -> None:
    refused = set()
    for action in decks.ACTIONS:
        change = {"action": action, "card_name": "Sol Ring", "zone": "side", **SIDE[action]}
        try:
            decks.parse_changes([change])
        except decks.DeckError as exc:
            assert "zone side" in str(exc), (action, str(exc))
            refused.add(action)
    assert refused == {"set_commander"}
    tools = flat(SKILL / "reference" / "tools.md")
    assert "With `side`, every action but `set_commander` works on those rows." in tools
    assert "are for the deck proper only" not in tools


def test_the_reference_says_what_archidekts_own_log_answers() -> None:
    tools = flat(SKILL / "reference" / "tools.md")
    row = tools[tools.index("| `list_snapshots` |") :][:900]
    assert "returns, instead of snapshots," in row
    assert all(f"`{field}`" in row for field in ("archidekt_log", "log_error", "removed_cards"))


def test_the_reference_says_that_a_category_change_takes_the_side_zone_too() -> None:
    tools = flat(SKILL / "reference" / "tools.md")
    assert "maybeboard and sideboard rows are left alone" not in tools
    assert "`set_category` (without `zone: side`) and `set_commander` touch every deck-proper row" in tools
