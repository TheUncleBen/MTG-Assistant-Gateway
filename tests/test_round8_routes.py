from __future__ import annotations

import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.routing import Mount, Route

from mtg_gateway.app import create_app

from .conftest import make_settings

READS = {"GET", "HEAD", "OPTIONS"}

SIGN_IN = "a sign-in step; its code or token works once"
SAME = "stores the value that is sent; a second send stores the same again"
GONE = "takes away one item by its number; a second send finds it gone"
WAITS = "makes a proposal that waits for the member; nothing is changed by sending it"
GUARDED = "the proposal's own state lets it be applied, rejected or undone once"
REUSED = "gives the running or just finished report back instead of a second one"
LOOKS = "reads only"

PAGE_NUMBER = "the page names the list by its own number, and a repeated save is known by it"

STATED = {
    "/authorize": SIGN_IN,
    "/authorize/confirm": SIGN_IN,
    "/token": SIGN_IN,
    "/register": SIGN_IN,
    "/revoke": SIGN_IN,
    "/login": SIGN_IN,
    "/login/app": SIGN_IN,
    "/logout": SIGN_IN,
    "/theme": SAME,
    "/layout": SAME,
    "/account": SAME,
    "/account/details": SAME,
    "/account/details/{section}": SAME,
    "/account/assistants": SAME,
    "/account/assistants/{slug}": SAME,
    "/account/profile": SAME,
    "/account/picture": SAME,
    "/home/dismiss": SAME,
    "/api/v1/prefs": SAME,
    "/binder/settings": SAME,
    "/lists/custom/picture": SAME,
    "/notifications/act": SAME,
    "/app/notifications/read": SAME,
    "/admin/users/{sub:path}": SAME,
    "/api/v1/admin/users/{sub:path}": SAME,
    "/admin/models": SAME,
    "/admin/scanner": SAME,
    "/admin/settings": SAME,
    "/social/api/decks/{deck_id}/vote": SAME,
    "/social/api/decks/{deck_id}/bookmark": SAME,
    "/social/api/users/{user_id}/follow": SAME,
    "/social/api/decks/{deck_id}/comments/{comment_id}": "changes or takes away one comment by its number",
    "/social/api/decks/{deck_id}/comments/{comment_id}/vote": SAME,
    "/watchlist/api/watch": "a card that is watched already stays one watched card",
    "/watchlist/api/unwatch": GONE,
    "/scan/api/sessions": PAGE_NUMBER,
    "/scan/api/sessions/{sid}": PAGE_NUMBER,
    "/scan/api/resolve": LOOKS,
    "/scan/api/prices": LOOKS,
    "/scan/api/identify": LOOKS,
    "/scan/api/miss": "a picture for the scanner's own tests; a second copy changes nothing of the member's",
    "/decks/api/folders/check": LOOKS,
    "/goldfish/guide": SAME,
    "/proposals/select": GUARDED,
    "/proposals/apply": GUARDED,
    "/proposals/{pid}": GUARDED,
    "/api/v1/proposals/{pid}/apply": GUARDED,
    "/api/v1/proposals/{pid}/reject": GUARDED,
    "/decks/{deck_id}/help": WAITS,
    "/decks/{deck_id}/report-to-archidekt": WAITS,
    "/decks/{deck_id}/registration": LOOKS,
    "/decks/{deck_id}/package": WAITS,
    "/decks/{deck_id}/contest": WAITS,
    "/decks/{deck_id}/lock": SAME,
    "/decks/{deck_id}/delete": GONE,
    "/decks/bulk": "moves or takes away decks by their numbers",
    "/forum/thread/{thread_id}/contest": WAITS,
    "/forum/thread/{thread_id}/report": WAITS,
    "/history/restore": WAITS,
    "/history/snapshots/{snap_id}/new-deck": WAITS,
    "/history/archidekt/remove": GONE,
    "/history/reports/{rid}/delete": GONE,
    "/history/snapshots/{snap}/delete": GONE,
    "/history/reports/{rid}/restore": SAME,
    "/history/models/remove": GONE,
    "/history/reports/{rid}/models/remove": GONE,
    "/history/reports/{rid}/forge/stop": SAME,
    "/history/reports/{rid}/forge/more": "refused while the report's games are still running",
    "/api/v1/reports": REUSED,
    "/api/v1/reports/{rid}": GONE,
    "/api/v1/reports/{rid}/forge/stop": SAME,
    "/api/v1/reports/{rid}/forge/more": "refused while the report's games are still running",
    "/decks/{deck_id}/report": REUSED,
}


def _routes(routes: Any, before: str = "") -> Iterator[tuple[str, Route]]:
    for route in routes:
        if isinstance(route, Mount):
            yield from _routes(route.routes or [], before + route.path)
        elif isinstance(route, Route) and set(route.methods or ()) - READS:
            yield before + route.path, route


def _calls(code: types.CodeType) -> set[str]:
    out = set(code.co_names)
    for part in code.co_consts:
        if isinstance(part, types.CodeType):
            out |= _calls(part)
    return out


def _numbered(work: Any, seen: set[int]) -> bool:
    work = getattr(work, "__func__", work)
    if not isinstance(work, types.FunctionType) or id(work) in seen:
        return False
    seen.add(id(work))
    if not work.__globals__["__name__"].startswith("mtg_gateway"):
        return False
    if work.__code__.co_qualname.startswith("Saves.numbered") or "once" in _calls(work.__code__):
        return True
    return any(_numbered(cell.cell_contents, seen) for cell in work.__closure__ or ())


@pytest.fixture(scope="module")
def writers(tmp_path_factory: pytest.TempPathFactory) -> dict[str, bool]:
    app = create_app(make_settings(Path(tmp_path_factory.mktemp("routes"))))
    out: dict[str, bool] = {}
    for path, route in _routes(app.routes):
        out[path] = out.get(path, True) and _numbered(route.endpoint, set())
    return out


def test_every_route_that_writes_is_numbered_or_says_why_not(writers: dict[str, bool]) -> None:
    assert len(writers) > 100
    bare = sorted(path for path, numbered in writers.items() if not numbered and path not in STATED)
    assert not bare, f"sent twice, these may act twice: {bare}"


def test_the_reasons_name_only_routes_without_a_number(writers: dict[str, bool]) -> None:
    assert not sorted(path for path in STATED if writers.get(path, True))
