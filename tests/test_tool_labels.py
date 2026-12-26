from __future__ import annotations

import re
from pathlib import Path

from starlette.routing import Route

from mtg_gateway import admin, cards, mf_proxy, tool_labels
from mtg_gateway import app as app_mod
from mtg_gateway.tool_labels import TOOLS, metric_label, tool_ask, tool_name

from .conftest import make_settings


def _registered_tools(tmp_path, monkeypatch) -> tuple[list[str], list]:
    servers = []
    build = app_mod.build_mcp_server
    monkeypatch.setattr(
        app_mod, "build_mcp_server", lambda state: servers.append(build(state)) or servers[-1]
    )
    app = app_mod.create_app(make_settings(tmp_path, watchlists_enabled=True))
    return [t.name for t in servers[-1]._tool_manager.list_tools()], app.routes


def test_every_registered_tool_has_a_readable_name_and_a_plain_ask(tmp_path, monkeypatch) -> None:
    tools, _routes = _registered_tools(tmp_path, monkeypatch)
    assert len(tools) > 30 and "watch_card" in tools
    missing = [t for t in tools if t not in TOOLS]
    assert not missing, f"tool_labels.TOOLS lacks {missing}"
    for t in tools:
        words = TOOLS[t]
        assert words.name and words.ask, t
        assert words.name[0].isupper() and words.ask[0].isupper(), t
        assert t not in (words.name, words.ask) and "_" not in words.name + words.ask, t
        assert "verif" not in (words.name + words.ask).lower(), t
        assert "—" not in words.name + words.ask, t


def test_every_passed_through_mystic_forge_tool_has_words_too() -> None:
    missing = sorted(mf_proxy.ALLOWED_TOOLS - set(TOOLS))
    assert not missing, missing


def test_every_api_route_admin_action_and_card_kind_is_named(tmp_path, monkeypatch) -> None:
    _tools, routes = _registered_tools(tmp_path, monkeypatch)
    recorded = set()
    for r in routes:
        if isinstance(r, Route) and r.path.startswith("/api/v1/") and r.path != "/api/v1/prefs":
            for m in r.methods or ():
                if m in ("GET", "POST", "DELETE", "PUT", "PATCH"):
                    recorded.add(f"{m} {r.path[len('/api/v1') :]}")
    assert recorded, "no API routes found"
    missing = sorted(recorded - set(tool_labels.API_ROUTES))
    assert not missing, f"tool_labels.API_ROUTES lacks {missing}"
    assert set(admin.ACTIONS) == set(tool_labels.ADMIN_ACTIONS)
    assert set(cards.LINK_KINDS) == set(tool_labels.CARD_KINDS)
    assert set(admin.METRIC_KINDS) <= set(tool_labels.METRIC_KINDS)
    assert tool_labels.METRIC_KINDS["card"] == "Chat card loads"


def test_the_api_route_table_matches_the_source() -> None:
    src = (Path(__file__).parents[1] / "src" / "mtg_gateway" / "api.py").read_text(encoding="utf-8")
    found = {f"{m} {p}" for p, m in re.findall(r'@route\("([^"]+)", "([A-Z]+)"', src)}
    assert found and found <= set(tool_labels.API_ROUTES), sorted(found - set(tool_labels.API_ROUTES))


def test_metric_labels_read_as_the_metrics_page_wants() -> None:
    assert tool_name("get_deck") == "Read a deck" and tool_ask("get_deck") == "Read my deck"
    assert (
        tool_ask("compare_decks") == "Compare two decks"
        and tool_ask("run_deck_report") == "Run a test report"
    )
    assert metric_label("tool", "get_deck") == "Read a deck"
    assert metric_label("error", "get_deck") == "Read a deck failed"
    assert metric_label("error", "server_error") == "Server error"
    assert metric_label("error", "made_up") == "Unknown error"
    assert (
        metric_label("tool", "(unknown)") == "Unknown tool"
        and metric_label("tool", "(unnamed)") == "Unknown tool"
    )
    assert metric_label("tool", "<script>") == "Unknown tool"
    assert metric_label("api", "GET /decks") == "List my decks (API)"
    assert metric_label("admin", "disable") == "Account disabled"
    assert metric_label("admin", "enable") == "Account turned back on"
    assert metric_label("admin", "revoke") == "Assistants' access and sign-ins revoked"
    assert metric_label("admin", "delete_data") == "Former member's data deleted"
    assert metric_label("card", "printings") == "Card printings"
    assert tool_labels.recorded_as("get_deck") == "Recorded as get_deck"
    assert tool_ask("nope") == ""


def test_the_proposal_and_report_reads_have_the_same_plain_name_in_lists_and_in_the_apps(
    tmp_path, monkeypatch
) -> None:
    servers = []
    build = app_mod.build_mcp_server
    monkeypatch.setattr(
        app_mod, "build_mcp_server", lambda state: servers.append(build(state)) or servers[-1]
    )
    app_mod.create_app(make_settings(tmp_path, watchlists_enabled=True))
    titles = {t.name: t.title for t in servers[-1]._tool_manager.list_tools()}
    want = {
        "proposal_status": "Read a proposal",
        "get_proposal": "Read a proposal from its chat card",
        "propose_delete_report": "Ask to delete a report",
    }
    assert {t: tool_name(t) for t in want} == want
    assert {t: titles[t] for t in want} == want
