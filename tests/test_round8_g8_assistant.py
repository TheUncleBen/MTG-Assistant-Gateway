from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from mtg_gateway import setup_hub

from .conftest import FakeIdP, Harness, make_settings, running, sse_json

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugin" / "mtg-gateway" / "skills" / "mtg-gateway"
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
        left = [
            a
            for a in tool["inputSchema"].get("properties", {})
            if not re.search(rf"`{a}[`?:]", " ".join(rows))
        ]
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
