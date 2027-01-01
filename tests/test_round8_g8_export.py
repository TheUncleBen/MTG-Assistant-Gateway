from __future__ import annotations

import re
from pathlib import Path

from .conftest import AUTO_PROXY, Stack, stack_with
from .test_companion import linked_browser
from .test_decks_and_proxy import call, mcp_token, structured
from .track_a_helpers import apply_any

stack_options = stack_with(AUTO_PROXY)
DOC = Path(__file__).resolve().parents[1] / "docs" / "EXPORT-IMPORT.md"
TAG = "Own,#37d67a"
COLUMNS = ("quantity", "printing", "finish", "categories", "commander", "side", "tag")


def _rows() -> dict[str, dict[str, str]]:
    table = DOC.read_text(encoding="utf-8").split("## What survives each trip", 1)[1]
    out = {}
    for line in table.splitlines():
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        if len(cells) == 10 and cells[1].startswith("gateway"):
            out[cells[0]] = dict(zip(COLUMNS, cells[2:9], strict=True))
    return out


def _say(cell: str) -> bool:
    return not cell.lower().startswith(("no", "drop", "n/a"))


async def test_the_table_of_exports_says_what_each_round_trip_keeps(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        h, ark = stack.h, stack.ark
        token = await mcp_token(h)

        async def put(tool: str, **args: object) -> None:
            p = structured(await call(h, token, tool, args))
            assert p["ok"], p["message"]
            assert (await apply_any(h, token, p["proposal_id"]))["ok"]

        await put(
            "propose_deck_categories",
            deck_id="42",
            changes=[{"action": "create", "category": "Toolbox", "not_in_price": True}],
        )
        for change in (
            {"action": "set_printing", "set_code": "SLD", "collector_number": "1074", "finish": "etched"},
            {"action": "set_category", "category": "Toolbox"},
            {"action": "set_label", "label": "Own", "color": "#37d67a"},
        ):
            await put("propose_deck_changes", deck_id="42", changes=[{"name": "Sol Ring", **change}])
        ark.add_side_row(42, "Opt", 2)

        async def read(ref: str) -> dict:
            return (await b.http.get(f"/decks/{ref}/export.json")).json()

        def ring(deck: dict) -> dict:
            return next(c for c in deck["cards"] if c["name"] == "Sol Ring" and c["in_deck"])

        def switches(deck: dict) -> set[str]:
            return {
                c["name"] for c in deck.get("category_settings") or [] if c.get("includedInPrice") is False
            }

        source = await read("42")
        assert ring(source)["label"] == TAG and "Toolbox" in switches(source)
        listed = structured(await call(h, token, "get_deck", {"deck_ref": "42"}))
        exports = {
            "gateway Archidekt text": (
                "decklist_text",
                (await b.http.get("/decks/42/export.archidekt.txt")).text,
            ),
            "gateway CSV": ("csv_text", (await b.http.get("/decks/42/export.csv")).text),
            "gateway JSON": ("json_text", (await b.http.get("/decks/42/export.json")).text),
            "gateway plain deck list": ("decklist_text", (await b.http.get("/decks/42/export.txt")).text),
            "gateway list with printings (`decklist_text`)": ("decklist_text", listed["decklist_text"]),
        }
        rows = _rows()
        for name, (field, text) in exports.items():
            made = structured(await call(h, token, "propose_new_deck", {"name": name[:40], field: text}))
            assert made["ok"], (name, made)
            applied = await apply_any(h, token, made["proposal_id"])
            copy = await read(applied["result"]["deck_id"])
            got = ring(copy)
            kept = {
                "quantity": sum(c["quantity"] for c in copy["cards"] if c["in_deck"])
                == sum(c["quantity"] for c in source["cards"] if c["in_deck"]),
                "printing": (got["set"], got["collector_number"]) == ("sld", "1074"),
                "finish": got["finish"] == "etched",
                "categories": got["categories"] == ["Toolbox"],
                "commander": any("Commander" in c["categories"] for c in copy["cards"]),
                "tag": got.get("label") == TAG,
            }
            said = rows[name]
            assert {k: _say(said[k]) for k in kept} == kept, name
            assert ("switches" in said["categories"] and "without" not in said["categories"]) == (
                "Toolbox" in switches(copy)
            ), name
            side = any(c["name"] == "Opt" and not c["in_deck"] for c in copy["cards"])
            assert said["side"].startswith("yes") == side, name
    finally:
        await b.http.aclose()
