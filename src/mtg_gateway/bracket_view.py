from __future__ import annotations

from typing import Any

from .theme import esc

BRACKET_NAMES = {1: "Exhibition (1)", 2: "Core (2)", 3: "Upgraded (3)", 4: "Optimized (4)", 5: "cEDH (5)"}


ESTIMATE_LABEL = "Archidekt's estimate from cards"


def bracket_name(value: Any) -> str:
    return str(BRACKET_NAMES.get(value, value))


def banner_bracket_html(deck: Any, stats: dict[str, Any]) -> str:
    if deck.edh_bracket:
        return f"<span class='bracket-set'>Bracket: {esc(bracket_name(deck.edh_bracket))}</span>"
    bracket = stats.get("bracket_estimate") or {}
    if not bracket.get("bracket"):
        return ""
    return (
        f"<span class='bracket-est'><span class='lg'>{ESTIMATE_LABEL}: </span>"
        f"{esc(bracket_name(bracket.get('bracket')))}</span>"
    )


def checks_bracket_row(checks: dict[str, Any]) -> tuple[str, str, bool] | None:
    br = checks.get("bracket") or {}
    if not br.get("set"):
        return None
    mismatches = br.get("mismatches") or []
    text = f"set on the deck to {esc(bracket_name(br['set']))}"
    if mismatches:
        text += " · not allowed there: " + esc("; ".join(mismatches))
        if br.get("estimate"):
            text += f" · {ESTIMATE_LABEL}: {esc(bracket_name(br['estimate']))}"
    return ("Bracket", text, br.get("ok", True))


def stats_bracket_html(stats: dict[str, Any]) -> str:
    bracket = stats.get("bracket_estimate") or {}
    own = stats.get("archidekt_bracket")
    if not bracket.get("bracket") and not own:
        return ""
    parts = ["<div class='bracket'><h3>Commander bracket</h3>"]
    if own:
        parts.append(
            f"<p><b class='orange'>Bracket: {esc(bracket_name(own))}</b> · set on the deck. This is the "
            "deck's bracket.</p>"
        )
    if bracket.get("bracket"):
        parts.append(f"<p>{ESTIMATE_LABEL}: <b>{esc(bracket_name(bracket.get('bracket')))}</b></p>")
        notes = bracket.get("notes") or []
        if notes:
            parts.append(
                "<ul class='bracket-notes'>"
                + "".join(f"<li>Archidekt notes: “{esc(n)}”</li>" for n in notes)
                + "</ul>"
            )
        basis = "; ".join(bracket.get("basis") or [])
        basis = basis[:1].upper() + basis[1:]
        parts.append(
            "<p class='small muted'>"
            + (esc(basis) + ". " if basis else "")
            + "Archidekt works this out from its own card flags (game changers, mass land denial, "
            "extra turns and two-card combos), so it says what the cards suggest, not how strong the "
            "deck plays.</p>"
        )
    parts.append("</div>")
    return "".join(parts)


def deck_card_bracket_text(bracket: Any) -> str:
    return f" - Bracket: {BRACKET_NAMES.get(bracket, bracket)}" if bracket else ""
