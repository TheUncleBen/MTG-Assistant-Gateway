from __future__ import annotations

import html
from typing import Any

from . import ui


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _live_attrs(shape: str, running: list[dict[str, Any]], deck_id: str = "") -> str:
    ids = " ".join(str(r["report_id"]) for r in running)
    deck = f" data-deck-id='{_esc(deck_id)}'" if deck_id else ""
    return f" data-running-live='{shape}' data-ids='{_esc(ids)}'{deck}"


def step_words(r: dict[str, Any]) -> tuple[str, str]:
    step = r.get("step") if isinstance(r.get("step"), dict) else {}
    text = str(step.get("text") or r.get("progress") or "").rstrip(".")
    if step and not text.startswith("Forge"):
        text = text[:1].lower() + text[1:]
    return text, str(step.get("elapsed_text") or "")


def deck_notice_html(running: list[dict[str, Any]], deck_id: str) -> str:
    if not running:
        return ""
    one = running[0]
    text, so_far = step_words(one)
    many = "Test running" if len(running) == 1 else f"{len(running)} tests running"
    return ui.need_row(
        "spinner",
        f"<span role='status'><b>{many}</b>: {_esc(text)}.</span>",
        so_far,
        ui.button_link("Open the report", f"/history/reports/{one['report_id']}"),
        tag="div",
        cls="testing",
        attrs=_live_attrs("deck", running, deck_id),
    )


def ended_words(ended: list[dict[str, Any]]) -> str:
    complete = all(r.get("status") == "complete" for r in ended)
    if len(ended) == 1:
        return "Test finished." if complete else "Test ended. Some parts did not run; the report says why."
    return "Tests finished." if complete else "Tests ended. Some parts did not run; the reports say why."


def deck_done_html(ended: list[dict[str, Any]]) -> str:
    if not ended:
        return ""
    go = (
        ui.button_link("Open the report", f"/history/reports/{ended[0]['report_id']}")
        if len(ended) == 1
        else ui.button_link("Open reports", "/reports")
    )
    head, _, rest = ended_words(ended).partition(".")
    more = f" {_esc(rest.strip())}" if rest.strip() else ""
    text = f"<span role='status'><b>{_esc(head)}</b>.{more}</span>"
    return ui.need_row("check", text, "", go, tag="div", cls="testing done")
