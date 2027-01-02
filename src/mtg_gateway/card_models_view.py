from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from . import ui
from .card_models import MAX_PER_MEMBER, SAME_SOLO_TEST, describe
from .mana import rules_html
from .theme import esc, icon

TITLE = "Card models"
PAGE = "/history/models"
_SYMBOLS = re.compile(r"(?:&quot;|&#34;|\")\{[^\s<]*")
REMOVE_ACTION = "/history/models/remove"
SUB_TEXT = "Notes that teach the solo test, which plays your deck by itself, what a card does."
EXPLAIN: tuple[tuple[str, str], ...] = (
    (
        "What is a card model?",
        "A short note that tells the quick solo test (the test that plays your deck by itself, "
        "hundreds of times, to see how it draws and casts) what one card does. For example, a card "
        "says “When this enters, draw two cards”. If the solo test can't read that card, it casts "
        "it and nothing happens, so your report never counts those two cards. A card model for "
        "it says just “When it enters: draw 2 cards”, and from then on your quick solo tests "
        "play the card that way. The solo test reads most cards by itself; card models are only "
        "for the ones it can't.",
    ),
    (
        "How is it different from looking up a card?",
        "Looking up a card shows it to you: its text, picture, rulings and prices. A card model "
        "teaches it to the quick solo test, so the test plays it. It doesn't change the card, "
        "your deck on Archidekt, or full games against opponents (Forge, where your gateway has "
        "it), which play nearly every card by its real rules.",
    ),
    (
        "How do I add one?",
        "Open a deck report and find “Played without their effect”. Press “Copy a request for your "
        "assistant” and paste it into Claude or ChatGPT. Your assistant reads each card's exact "
        "text, writes the models it can and runs a new report. The gateway checks each model and "
        "saves the ones that pass. Some cards can't be modeled, such as cards that only matter "
        "against opponents.",
    ),
    (
        "How do I change or remove one?",
        "Open a card model below. “Ask your assistant to change it” copies a request that holds "
        "what is saved now; the corrected model your assistant saves replaces it. Remove deletes "
        "it, and later tests play the card without its effect again. Reports that already ran "
        "keep their numbers.",
    ),
    (
        "Who sees them?",
        f"Only you. Your card models play only in your own quick solo tests, never in anyone "
        f"else's. You can keep up to {MAX_PER_MEMBER}.",
    ),
)
EMPTY_TITLE = "No card models yet"
EMPTY_TEXT = "Open “How do I add one?” above to make your first."
WHAT_HEADING = "What your quick solo tests do with it"
SAVED_HEADING = "Exact saved data"
CHANGE_LABEL = "Ask your assistant to change it"
OLDER_TEXT = (
    "Saved for an older version of the solo test. Ask your assistant to check it again: a saved "
    "model it rewrites is checked against the current version."
)
REMOVE_TEXT = (
    "Later solo tests play “{card}” without its effect again, until a new card model is saved. "
    "The reports that already played it keep their numbers."
)
BACK_PREFIXES = ("/history/", "/decks/")


def _symbols_whole(saved: str) -> str:
    return _SYMBOLS.sub(r"<span class='brk'>\g<0></span>", saved)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).casefold()).strip("-") or "card"


def safe_back(back: str | None, default: str = PAGE) -> str:
    b = str(back or "")
    if b.startswith(BACK_PREFIXES) and not b.startswith("//") and "\n" not in b and len(b) <= 200:
        return b
    return default


def opener(*, kind: str = "plain", cls: str = "") -> str:
    return ui.button_link(TITLE, PAGE, kind=kind, cls=cls, icon_name="layers")


def anchor(name: str) -> str:
    return f"{PAGE}#m-{slug(name)}"


def _when(m: dict[str, Any]) -> str:
    added, changed = m.get("added_at"), m.get("updated_at")
    if changed and added and int(changed) != int(added):
        return f"changed {ui.when(changed)}"
    return f"added {ui.when(added or changed)}" if (added or changed) else ""


def change_request(name: str, model: dict[str, Any] | None) -> str:
    saved = ""
    if model:
        words = " ".join(describe(model))
        saved = (
            f" It is saved as {json.dumps(model, separators=(',', ':'))}, which in plain words is: {words}"
        )
    return (
        f"My MTG gateway keeps a card model for “{name}” that my quick solo tests play.{saved} "
        "Check it against the card's exact Oracle text (the gateway's card text and rules tools, "
        "never from memory) and tell me whether it is right. If it should change, write the "
        f"corrected model and run a new deck report for one of my decks that holds {name}, with the "
        "corrected model as its annotation, so the gateway saves it in place of the old one. Then "
        "tell me what you changed."
    )


def _item(m: dict[str, Any]) -> str:
    name = str(m.get("name") or "")
    sid = slug(name)
    model = m.get("model") if isinstance(m.get("model"), dict) else None
    when = _when(m)
    lines = describe(model) if model else []
    what = (
        "<ul class='mm-does'>" + "".join(f"<li>{rules_html(t)}</li>" for t in lines) + "</ul>"
        if lines
        else "<p class='muted'>The saved model could not be read.</p>"
    )
    older = (
        f"<p class='notice warn mm-older'>{esc(OLDER_TEXT)}</p>"
        if model and m.get("sim_version") and m.get("sim_version") not in SAME_SOLO_TEST
        else ""
    )
    raw = (
        f"<details class='mm-raw'><summary class='fold-btn'>{esc(SAVED_HEADING)}</summary>"
        f"<pre>{_symbols_whole(esc(json.dumps(model, indent=2)))}</pre></details>"
        if model
        else ""
    )
    ask_id = f"mm-ask-{sid}"
    actions = (
        "<div class='mm-acts'>"
        f"<button type='button' class='btn btn-plain cardlink' data-card='{esc(name)}'>"
        f"{icon('card')} Open card</button>"
        f"<button type='button' class='btn btn-plain copybtn' data-copy='{ask_id}'>{icon('copy')}"
        f"<span class='label'>{esc(CHANGE_LABEL)}</span></button>"
        f"<a class='btn btn-outline-danger mm-rm' href='{PAGE}?remove={quote(name)}' "
        f"data-remove-model='{esc(name)}'>{icon('trash')} Remove</a>"
        f"<span id='{ask_id}-status' class='sr-only' role='status' aria-live='polite'></span>"
        f"<textarea id='{ask_id}' class='sr-only' readonly tabindex='-1' "
        f"aria-label='{esc(CHANGE_LABEL)}: {esc(name)}'>{esc(change_request(name, model))}</textarea>"
        "</div>"
    )
    return (
        f"<li class='mm-item' id='m-{sid}' data-name='{esc(name.casefold())}' data-card='{esc(name)}'>"
        f"<details><summary class='mm-sum'><span class='mm-t'><span class='nm'>{esc(name)}</span>"
        + (f"<span class='mm-when'>{when}</span>" if when else "")
        + f"</span>{icon('chev', cls='i chev')}</summary>"
        f"<div class='mm-body'><h3>{esc(WHAT_HEADING)}</h3>{what}{older}{raw}{actions}</div></details>"
        f"<button type='button' class='kebab' aria-label='Menu for {esc(name)}'>{icon('more')}</button>"
        "</li>"
    )


def explain_html() -> str:
    rows = "".join(
        f"<details class='mm-q'{' open' if i == 0 else ''}><summary>{esc(q)}"
        f"{icon('chev', cls='i chev')}</summary><p>{esc(a)}</p></details>"
        for i, (q, a) in enumerate(EXPLAIN)
    )
    return f"<section class='mm-explain' aria-label='About card models'>{rows}</section>"


def page_html(models: list[dict[str, Any]], *, csrf: str, remove: str = "", notice_html: str = "") -> str:
    body = [ui.back_link("Account", "/account"), ui.page_head(TITLE, SUB_TEXT), notice_html, explain_html()]
    if models:
        n = len(models)
        body.append(
            f"<section class='mm-mine' aria-labelledby='mm-mine-h'><div class='list-head mm-top'>"
            f"<h2 id='mm-mine-h'>Your card models&nbsp;<span class='ui-sub'>{n:,}</span></h2>"
            + (
                "<div class='field mm-search'><label for='mm-q' class='sr-only'>Search your card models"
                "</label>"
                + ui.search_field(
                    "q",
                    placeholder="Cards by name|Cards",
                    input_id="mm-q",
                    attrs=" data-models-filter autocomplete='off'",
                )
                + "</div>"
                if n > 5
                else ""
            )
            + "</div><p class='sr-only' data-models-count role='status' aria-live='polite'></p>"
            f"<ul class='mm-list' data-models-list>{''.join(_item(m) for m in models)}</ul>"
            "<div data-models-none hidden>"
            + ui.empty("No card model matches that name", "Clear the search to see them all.")
            + "</div></section>"
        )
    else:
        body.append(ui.empty(EMPTY_TITLE, EMPTY_TEXT))
    body.append(
        f"<form id='mm-rm-f' method='post' action='{REMOVE_ACTION}' hidden>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"<input type='hidden' name='back' value='{PAGE}'>"
        "<input type='hidden' name='card' value=''></form>"
    )
    out = f"<div class='mm-page'>{''.join(body)}</div>"
    if remove:
        out += confirm_box_html(remove, csrf=csrf, back=PAGE)
    return out


def confirm_box_html(card: str, *, csrf: str, back: str) -> str:
    fid = f"rm-mine-{slug(card)}-f"
    body = (
        f"<form id='{fid}' method='post' action='{REMOVE_ACTION}'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"<input type='hidden' name='back' value='{esc(back)}'>"
        f"<input type='hidden' name='card' value='{esc(card)}'></form>"
        f"<p>{esc(REMOVE_TEXT.format(card=card))}</p>"
    )
    return ui.box(
        f"rm-mine-{slug(card)}",
        f"Remove the card model of “{card}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Remove", kind="danger-solid", form=fid, icon_name="trash"),
        ],
        open=True,
        close_href=PAGE,
    )


CSS = """
.mm-explain{margin:1rem 0 1.5rem;border:1px solid var(--border-soft);border-radius:14px;overflow:hidden;
  background:var(--surface)}
.mm-q+.mm-q{border-top:1px solid var(--border-soft)}
.mm-q summary,.mm-sum{display:flex;align-items:center;gap:8px;min-height:48px;padding:8px min(1rem,5vw);
  cursor:pointer;list-style:none;font-weight:600}
.mm-q summary::-webkit-details-marker,.mm-sum::-webkit-details-marker{display:none}
.mm-q summary .chev,.mm-sum .chev{margin-left:auto;flex:none;transition:transform .15s}
.mm-q[open] summary .chev,.mm-item details[open] .mm-sum .chev{transform:rotate(180deg)}
.mm-q p{margin:0;padding:0 min(1rem,5vw) 1rem;color:var(--text-muted);line-height:1.5}
.mm-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem 1rem;
  margin:0 0 .5rem}
.mm-top h2{margin:0}
.mm-top > h2{flex-grow:1000}
.mm-search{margin:0;flex:1 1 20rem;min-width:min(100%,14rem)}
@media (max-width:600px){.mm-search{max-width:none}}
.mm-search input{width:100%}
.mm-list{list-style:none;margin:0;padding:0;border:1px solid var(--border-soft);border-radius:14px;
  overflow:hidden;background:var(--surface)}
.mm-item{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:start}
.mm-item+.mm-item{border-top:1px solid var(--border-soft)}
.mm-item[hidden]{display:none}
.mm-item>details{min-width:0;container-type:inline-size}
.mm-sum{padding:8px 0 8px min(1rem,5vw)}
.mm-t{display:flex;flex-direction:column;min-width:0;flex:1 1 auto}
.mm-sum .nm{overflow-wrap:break-word;font-size:var(--size-sub);font-weight:700}
.mm-item:not(.wide-word) .mm-when{margin-right:calc(-1 * (1.1em + 8px))}
.mm-when{color:var(--text-muted);font-weight:400;font-size:.85rem;overflow-wrap:break-word}
.mm-item>.kebab{margin:2px 4px 0 0}
.mm-item>.kebab.ww-trail{margin-right:4px!important}
.mm-sum > .chev{align-self:flex-start;margin-top:calc(var(--ctl,44px) / 2 - 6px - .5em)}
@container (max-width:14em){.mm-sum > .chev{position:relative;z-index:1;margin-right:-.25rem}}
.mm-item.wide-word > details{grid-column:1 / -1;grid-row:1}
.mm-item.wide-word .mm-sum{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:0;
  align-items:center;margin-right:calc(var(--ctl-icon,44px) + 4px)}
.mm-item.wide-word .mm-sum > .mm-t{display:contents}
.mm-item.wide-word .mm-sum .nm{grid-column:1 / -1;grid-row:1;margin-right:calc(-1 * (var(--ctl-icon,
  44px) + 4px))}
.mm-item.wide-word .mm-sum .mm-when{grid-column:1;grid-row:2}
.mm-item.wide-word .mm-sum > .chev{grid-column:2;grid-row:2;margin-top:calc(.6rem - .5em)}
.mm-item.wide-word .mm-body{margin-right:0}
.mm-body{padding:0 min(1rem,5vw) 1rem;margin-right:calc(-1 * (var(--ctl-icon,44px) + 4px))}
@media (scripting:none){ :is(.mm-item > .kebab,.mm-acts > button){display:none} .mm-body{margin-right:0} }
.mm-body h3{margin-top:.25rem}
.mm-body textarea.sr-only{left:0;min-width:0;max-width:1px}
.mm-does{list-style:disc;margin:0 0 .75rem;padding-left:1.1em;line-height:1.5;overflow-wrap:break-word}
.mm-does li+li{margin-top:.25rem}
.mm-older{margin:0 0 .75rem}
.mm-raw{margin:0 0 .75rem}
.mm-raw > summary.fold-btn{margin-bottom:.5rem}
.mm-raw pre{margin:0;padding:.75rem;border-radius:var(--radius-panel);background:var(--surface-2,var(--bg));
  border:1px solid var(--border-soft);font-size:.85rem;line-height:1.4;white-space:pre-wrap;
  overflow-wrap:break-word;max-height:20rem;overflow:auto}
.mm-acts{display:flex;flex-wrap:wrap;gap:.5rem}
.mm-acts .cardlink:hover{text-decoration:none}
.mm-acts > *{flex:1 1 0;min-width:min-content}
.mm-acts .btn{margin:0;justify-content:center;gap:.4rem}
.gf-models,.rv-models{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin:.5rem 0 0}
.gf-models .btn,.rv-models .btn{margin:0}
"""
