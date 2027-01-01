from __future__ import annotations

import json
from typing import Any


def without_rows(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for change in changes:
        left = dict(change)
        if left["action"] != "add":
            row = left.pop("relation_id", None)
            assert type(row) is int, f"no row named: {change}"
        if left["action"] in ("set_quantity", "remove"):
            seen = left.pop("seen", None)
            assert type(seen) is int, f"no count seen: {change}"
        out.append(left)
    return out


def undo_changes(response: Any) -> list[dict[str, Any]]:
    assert json.loads(response.request.post_data)["undo"]
    return response.json()["undone"]["changes"]


def log_undos(page: Any, sent: list[list[dict[str, Any]]]) -> None:
    def on_response(response: Any) -> None:
        if "/edit" in response.url and '"undo"' in (response.request.post_data or ""):
            sent.append(undo_changes(response))

    page.on("response", on_response)
