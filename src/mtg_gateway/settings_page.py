from __future__ import annotations

import html
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from . import page_read, ui
from .config import MANAGED_SETTINGS, STACK_LOCK_HOW, LiveSettings, SettingError, SettingSpec, _number
from .modes import MODE_LABELS, options_html
from .theme import icon
from .ui import label as label_html

GROUPS: tuple[tuple[str, str, str], ...] = (
    ("approvals", "Approvals", "How members' assistants may apply changes, and how long a change waits."),
    ("sync", "Deck sync", "How often the gateway checks Archidekt for changed decks."),
    (
        "backups",
        "Backups",
        "Copies kept before every edit, and the nightly backup of the gateway's database.",
    ),
    ("simulation", "Tests", "Forge games for deck tests."),
    ("watchlists", "Watchlists and prices", "Watched cards and decks, and the daily price check."),
    ("general", "General", "The gateway's name and housekeeping."),
    (
        "signin",
        "Sign-in",
        "How long members stay signed in on the website and in the Android app, and how long an "
        "assistant's access lasts before it renews it. A change applies to the next sign-in.",
    ),
    (
        "pacing",
        "Archidekt and Scryfall pacing",
        "How often the gateway asks Archidekt and Scryfall. All but one can only be set to ask less "
        "often than the gateway's defaults, to stay gentle on their servers.",
    ),
    (
        "scan",
        "Card scanning (advanced)",
        "Thresholds for recognising scanned cards. The defaults suit most cameras.",
    ),
)
FOLDED = frozenset({"scan"})
PURPOSE = "Settings for the whole gateway. One that your stack sets is greyed out and changes only there."

TEXT: dict[str, tuple[str, str]] = {
    "approval_mode_default": (
        "Approval mode for new members",
        "Used until a member picks their own mode on Assistants (Account).",
    ),
    "approval_mode_max": (
        "Highest approval mode allowed",
        "Members can't pick a mode above this one.",
    ),
    "auto_apply_max_rows": (
        "Rows a small edit may have",
        f"With \u201c{MODE_LABELS['semi']}\u201d, an edit with at most this many card rows counts as small.",
    ),
    "auto_big_edit_rows": (
        "Rows before an edit counts as big",
        f"With \u201c{MODE_LABELS['auto']}\u201d, an edit with more card rows than this waits for the "
        "member.",
    ),
    "proposal_expiry_days": (
        "Days a change waits for approval",
        "A change nobody approves in this time expires.",
    ),
    "apply_in_chat": (
        "Apply buttons in the chat",
        "Claude and ChatGPT show each change as a card with Apply and Reject buttons.",
    ),
    "browser_session_ttl": (
        "Website sign-in when unused",
        "A member who doesn't use the website or the Android app for this long signs in again. "
        "Each use starts the time again.",
    ),
    "browser_session_max_age": (
        "Longest website sign-in",
        "However much it is used, a website or Android app sign-in ends this long after it was made.",
    ),
    "access_token_ttl": (
        "Assistant access",
        "How long an assistant can use the gateway before it asks for new access. It does that by "
        "itself, without the member.",
    ),
    "refresh_token_ttl": (
        "Assistant refresh",
        "How long an assistant can keep asking for new access. After this, the member connects it again.",
    ),
    "deck_sync_minutes": (
        "Check Archidekt for deck changes every",
        "For members with changes waiting. 0 turns the background check off.",
    ),
    "archidekt_backups": (
        "Keep a backup copy on Archidekt",
        "Before an edit is applied, the deck is copied into the member's private backup folder on Archidekt "
        "(not for the deck page's own saves, Card search's Add to deck, or a pasted list or scan added on "
        "the deck page with its box unticked). An edit within 15 minutes of the deck's last copy, or "
        "with the deck unchanged since, shares that copy instead of making another.",
    ),
    "archidekt_backup_folder": (
        "Backup folder on Archidekt",
        "Each member's own private folder on Archidekt, made when their first backup copy needs it. A new "
        "name applies to the next copy; copies already made stay where they are.",
    ),
    "archidekt_backup_copies": (
        "Backup copies kept per deck",
        "Older copies are deleted from the backup folder on Archidekt, one at a time, once that deck gets "
        "its next new backup copy. A copy the member changed or moved, or one the gateway couldn't "
        "delete, is kept and no longer counts toward this number. Copies made before version 0.7.29 "
        "(Oct\u00a018,\u00a02026) are never deleted and don't count toward it either.",
    ),
    "archidekt_backup_box_default": (
        "Backup box ticked by default",
        "Whether the “Also keep a backup copy on Archidekt” box of the deck page's “Paste a list” and "
        "“Add from a scan” starts ticked.",
    ),
    "snapshots_per_deck": (
        "Restore points kept per deck",
        "Kept on the gateway, newest first, for History, then Restore. A member's own edits on the deck page "
        "count apart, with the same number, so they never push out the one from before an assistant's "
        "change. Restore points that record a backup copy the gateway may still delete are kept too.",
    ),
    "backup_hour_utc": ("Nightly backup hour (UTC)", "When the gateway backs up its own database."),
    "backup_keep_days": (
        "Days of nightly backups kept",
        "Older backup files are deleted, and so are older copies saved before database upgrades.",
    ),
    "forge_games": (
        "Forge games per report",
        "How many games a new report plays in all. More games give steadier numbers and take longer. "
        "The button \u201cPlay more games\u201d on a report adds this many again. "
        "\u201cForge games played at once\u201d only sets how many of them play side by side.",
    ),
    "forge_parallel_games": (
        "Forge games played at once",
        "How many of one report's games Forge plays side by side, so the report finishes sooner. "
        "It doesn't change how many games a report plays: that is \u201cForge games per report\u201d. "
        "Forge plays fewer at once when it has no room for more.",
    ),
    "watchlists_enabled": (
        "Watchlist and price features",
        "Shows the Watchlist page, the price buttons and the watch tools.",
    ),
    "watch_max_cards": (
        "Cards one member may watch",
        "0 means no limit. To switch watching off, use the “Watchlist and price features” switch.",
    ),
    "watch_max_decks": (
        "Decks one member may watch",
        "Each watched deck is read from Archidekt once a day. 0 turns deck watching off.",
    ),
    "price_history_days": (
        "Days of prices kept",
        "Daily prices and deck values older than this are deleted.",
    ),
    "price_hour_utc": (
        "Daily price check hour (UTC)",
        "When prices are checked and summaries are sent.",
    ),
    "server_name": ("Gateway name", "Shown in the top bar, on sign-in and in Claude's connector list."),
    "update_check": (
        "Check for new versions",
        "Twice a day, one anonymous request to GitHub. Admins see a notice when a new version is out.",
    ),
    "printings_copy": (
        "Keep a local copy of card printings",
        "Used only when Scryfall can't be reached. About 55 MB, refreshed daily. Turning it off "
        "deletes the copy.",
    ),
    "log_level": ("Log detail", "How much the gateway writes to its log. INFO suits most servers."),
    "archidekt_calls_per_10_min": (
        "Archidekt work per member per 10 minutes",
        "Deck reads, changes and applies one member may start.",
    ),
    "archidekt_min_interval": ("Time between Archidekt requests", "For everyone together."),
    "archidekt_max_per_minute": (
        "Archidekt requests per minute",
        "For everyone together; 30 by default. Fewer is gentler on Archidekt, and large changes take "
        "longer. Raise it only if Archidekt has said it can take more.",
    ),
    "archidekt_retries": ("Retries of a failed Archidekt read", "Writes are never retried."),
    "archidekt_backoff_base": ("Wait before a retry", "Doubles with each retry, up to 10 seconds."),
    "archidekt_cache_seconds": ("Reuse public deck reads for", "Cleared by any change the gateway sends."),
    "archidekt_card_cache_seconds": (
        "Reuse card lookups for",
        "Card details read from Archidekt are reused for this long.",
    ),
    "scryfall_lookup_interval": ("Time between Scryfall lookups", "For card scanning."),
    "scan_fuzzy_min_similarity": (
        "Lowest name similarity accepted",
        "How close a read name must be to a card's name.",
    ),
    "scan_fuzzy_confident_similarity": (
        "Name similarity accepted at once",
        "Accepted without a second lookup.",
    ),
    "scan_ambiguity_margin": ("Closest two names may be", "Closer than this, the result is unsure."),
    "scan_auto_add_confidence": (
        "Reading confidence to add without a tap",
        "Continuous scanning only.",
    ),
    "scan_foil_star_ink_ratio": ("Foil star threshold", "For spotting the foil star on the collector line."),
    "scan_glare_ratio": ("Glare threshold", "Share of blown-out title pixels that shows the glare hint."),
    "scan_min_ocr_confidence": (
        "Lowest reading confidence looked up",
        "Continuous scanning only. Below this, the title goes to the unidentified list.",
    ),
    "scan_art_enabled": ("Artwork check", "Matches the card's art to pick the right printing."),
    "scan_art_max_distance": ("Largest artwork difference", "Lower is stricter."),
    "scan_art_min_margin": ("Artwork lead over the next match", "Raise it for fewer wrong picks."),
    "scan_art_max_printings": ("Printings learned per card", "The newest ones first."),
    "scan_art_image_interval": ("Time between image downloads", "From Scryfall's image server."),
    "scan_art_images_per_hour": ("Image downloads per hour", "For everyone together."),
    "scan_art_max_galleries": (
        "Cards whose printings are kept",
        "The artwork check keeps what it learned for this many of the most recently scanned cards.",
    ),
    "scan_art_gallery_idle_days": ("Forget a card's printings after", "Days without a scan of that card."),
}

CONFIRM: dict[str, tuple[str, str]] = {
    "archidekt_backups": (
        "off",
        "I understand that with this off, edits have no copy on Archidekt to go back to. Restore points "
        "on the gateway are still kept.",
    ),
    "archidekt_backup_copies": (
        "lower",
        "I understand that each deck's copies past the new number are deleted from the backup folder on "
        "Archidekt, one at a time, once that deck gets its next new backup copy. Copies a member changed "
        "or moved are kept and no longer count. Copies made before version 0.7.29 (Oct\u00a018,\u00a02026) "
        "are never deleted and don't count toward the number.",
    ),
    "snapshots_per_deck": (
        "lower",
        "I understand that restore points past the new number are deleted at the next hourly clean-up.",
    ),
}


def needs_confirm(key: str, before: Any, after: Any) -> bool:
    rule = CONFIRM.get(key)
    if rule is None:
        return False
    if rule[0] == "off":
        return bool(before) and not after
    return after < before


SETTINGS_CSS = """
.set-page{max-width:none}
.set-page .notice{margin:0 0 1rem}
.set-nav{margin:0 0 1rem;scroll-margin-top:4.5rem}
.set-nav:focus{outline:none}
.set-back{display:none;margin:0 0 .75rem}
@media (max-width:599.98px){ .set-back{display:flex;justify-content:flex-end}
  .set-back .ui-cap{padding-inline:min(.86rem,5.2vw - .35rem);gap:min(6px,3vw - .25rem)}
  .set-back svg.i{transform:rotate(90deg)} }
.set-group{padding:1rem 1rem .25rem;scroll-margin-top:4.5rem}
.set-group .gh{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .75rem;margin:0 0 .15rem}
.set-group .gh h2,.set-group .sum h2{margin:0}
.set-group .sum h2{overflow-wrap:break-word;min-width:min-content}
.set-group .intro{margin:0 0 .25rem}
.set-group details:not(.mode-info) > summary{list-style:none;display:flex;align-items:center;
  justify-content:space-between;gap:.75rem;min-height:var(--ctl);cursor:pointer;margin:-.25rem 0 .5rem}
.set-group details > summary::-webkit-details-marker{display:none}
.set-group details > summary .sum{display:flex;flex-wrap:wrap;align-items:center;gap:.2rem .75rem;
  min-width:0}
.set-group details > summary .sum .ui-sub{margin:0}
.set-group details > summary > svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em);flex:none}
.set-group details[open] > summary > svg.i{transform:rotate(180deg)}
.set-row{display:grid;grid-template-columns:minmax(0,1fr) 16rem;gap:.35rem 1.5rem;align-items:start;
  padding:.85rem 0;border-top:1px solid var(--border-soft);scroll-margin-top:4.5rem}
@media (min-width:720px){ @container not (max-width:40em){
  .set-row:has(> .set-ctl > .ui-unit){grid-template-columns:minmax(0,1fr) 11rem} } }
.set-row.sw,.set-row.sw.ui-row{grid-template-columns:minmax(0,1fr) auto!important;column-gap:1rem}
.set-row.sw .set-ctl{grid-column:2;grid-row:1;align-items:flex-end}
.set-row.sw .set-ctl .reset{align-self:auto}
.set-sw{min-height:var(--ctl);margin:0;gap:.5rem;font-weight:700}
.set-sw .w-on,.set-sw .w-off{display:none}
.set-row.locked .set-sw input:checked ~ .w-on,.set-row.locked .set-sw input:not(:checked) ~ .w-off{
  display:inline}
.set-row.locked .set-sw{cursor:not-allowed;color:var(--text-muted)}
.set-row .set-sw input:disabled{opacity:0}
.set-row.locked .set-sw .track{opacity:.6}
form > .set-row:not(.set-row ~ .set-row){border-top:0}
.set-row.sw:not(.locked) > .set-ctl > .set-sw{
  margin-right:calc(-1 * max(0px,var(--ctl) - max(40px,2.8571em)))}
.set-row:has(.set-choices){grid-template-columns:minmax(0,1fr)}
.set-row .sl{display:flex;flex-direction:column;align-items:flex-start;gap:.3rem}
.set-badges{display:flex;flex-wrap:wrap;gap:.3rem;max-width:100%}
.set-label{display:inline;margin:0;font-weight:700}
.set-label.even{display:inline-block;vertical-align:top}
.set-help{margin:.3rem 0 0;color:var(--text-muted);font-size:.88rem;line-height:1.4}
.set-src{margin:.3rem 0 0;font-size:.86rem}
.set-src code{font-size:.8rem}
.set-lock code{overflow-wrap:break-word}
.set-lock .glue code{padding-inline:.15em}
.set-lock .glue code > :is(.brk,.brk-long){max-width:calc(100% - .3em)}
.set-ctl{display:flex;flex-direction:column;gap:.35rem;min-width:0}
.set-ctl input:not([type=radio]):not([type=checkbox]),.set-ctl select:not(.msel-native),.set-ctl .msel-btn,
.set-ctl textarea{width:100%;margin:0}
.set-ctl .ui-unit{max-width:16rem}
.set-ctl .range{margin:0;color:var(--text-muted);font-size:.84rem}
.set-ctl .reset{align-self:stretch;min-height:var(--ctl);margin:0}
.set-choices legend{position:absolute;width:1px;height:1px;overflow:hidden;
  clip:rect(0 0 0 0);white-space:nowrap}
.set-choices{margin:0;padding:0;min-width:0}
.set-row.locked .set-choices{border-style:dashed}
.set-row.locked .set-choices > *{background:var(--surface-2)}
.set-row.locked .set-choices .mode-pick{cursor:not-allowed}
.set-row.locked .set-choices > :has(:checked){box-shadow:inset 0 0 0 2px var(--text-muted)}
@container (max-width:12em){.set-choices .mode-body.mode-body{padding-inline:8px}}
.set-choices .mode-opt{container-type:inline-size}
@container (max-width:11em){
  .set-choices .mode-pick{padding-inline:8px 10px}
  .set-choices details.mode-info > summary{position:relative;top:0;right:0;margin:-8px 2px 2px auto} }
@media (max-width:599.98px){.set-choices.mode-list{margin:0;border:1px solid var(--card-border);
  border-radius:var(--radius-panel)}}
.set-confirm{grid-column:1 / -1;margin:.25rem 0 0;padding:.6rem .75rem;border-left:4px solid var(--orange);
  background:var(--orange-tint);border-radius:var(--radius)}
.set-confirm[hidden]{display:none}
.set-confirm .lead{display:flex;gap:.4rem;align-items:flex-start;margin:0 0 .25rem;color:var(--orange-text);
  font-weight:700;font-size:.92rem}
.set-confirm .lead[hidden]{display:none}
.set-confirm .lead svg.i{width:max(18px,1.2857em);height:max(18px,1.2857em);flex:none;margin-top:.05rem}
.set-confirm .check{margin:0}
.set-save{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:.5rem 1rem;
  padding:.85rem 0 .75rem;border-top:1px solid var(--border-soft)}
.set-save .ui-hint{order:-1;margin-right:auto}
.set-save button{margin:0}
.set-save .primary{min-width:0;max-width:100%;white-space:normal}
.set-save .ui-hint{margin:0}
.set-save .save-app{display:none}
.set-save .save-app::before{content:"Save"}
p.set-saved{margin:0} ul.set-saved{margin:.35rem 0 0;padding-left:1.2rem}
.only-locked .set-row:not(.locked),.only-locked .set-group:not(.has-locked),
.only-locked .set-save{display:none}
@media (max-width:719.98px){
  .set-row{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:599.98px){
  body.app .set-save .save-what{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);
    white-space:nowrap}
  body.app .set-save .save-what + .save-app{display:inline}
}
html body.app .save-head.save-head > .set-save > .primary{flex:0 1 auto}
html body.app .save-head.save-head.save-under > .set-save,
html body.app .save-head.save-head.save-under > .set-save > .primary{flex:1 1 100%}
.set-group form{container-type:inline-size}
@media (min-width:720px){ @container (max-width:40em){ .set-row{grid-template-columns:minmax(0,1fr)} } }
@container (max-width:17em){ .set-row.sw,.set-row.sw.ui-row{display:flow-root}
  .set-row.sw .set-ctl{float:right;margin:0 0 .25rem 1rem}
  .set-row.sw .set-ctl:not(:has(.reset)){margin-top:calc((1.2em - var(--ctl)) / 2);margin-bottom:0}
  .set-row.sw .sl{display:block}.set-row.sw .sl > .set-badges{margin-top:.3rem;width:fit-content}
  .set-row.sw.wide-word,.set-row.sw.ui-row.wide-word{display:grid;
    grid-template-columns:minmax(0,1fr) auto !important;column-gap:.75rem;align-items:start}
  .set-row.sw.wide-word > .set-text{display:contents}
  .set-row.sw.wide-word > .set-text > *{grid-column:1 / -1}
  .set-row.sw.wide-word .sl{grid-column:1 / -1;grid-row:1}
  .set-row.sw.wide-word > .set-ctl{float:none;grid-column:2;grid-row:2;margin:.25rem 0 0;
    align-items:flex-start}
  .set-row.sw.wide-word .set-help{grid-column:1;grid-row:2;margin-top:.25rem} }
@container (max-width:12em){ .set-row.sw.wide-word .set-help{grid-column:1 / -1;grid-row:3}
  .set-row.sw.wide-word > .set-ctl{grid-column:1 / -1;justify-self:end;margin:-.35rem 0}
  .set-row.sw.wide-word .set-help.set-help{margin-top:0} }
@container (max-width:17em){ .set-row.sw.locked:not(.wide-word){--up:calc((var(--ctl) - 1.2em) / 2);
    display:flex;flex-wrap:wrap;align-items:flex-start;gap:0 .5rem;padding-top:calc(.85rem - var(--up))}
  .set-row.sw.locked:not(.wide-word) > .set-text{display:contents}
  .set-row.sw.locked:not(.wide-word) > .set-text > *{order:3;flex:0 0 100%}
  .set-row.sw.locked:not(.wide-word) > .set-text > .sl{display:contents}
  .set-row.sw.locked:not(.wide-word) > .set-text > .sl > .set-label{order:1;flex:1 1 min-content;
    padding-top:var(--up)}
  .set-row.sw.locked:not(.wide-word) > .set-text > .sl > .set-badges{order:3;flex:0 0 100%}
  .set-row.sw.locked:not(.wide-word) > .set-ctl.set-ctl{order:2;float:none;margin:0 0 0 auto}
  .set-row.sw.name-over.name-over:not(.wide-word){display:flow-root;padding-top:.85rem}
  .set-row.sw.name-over:not(.wide-word) > .set-text,
  .set-row.sw.name-over:not(.wide-word) > .set-text > .sl{display:block}
  .set-row.sw.name-over:not(.wide-word) > .set-text > .sl > .set-label{padding-top:0}
  .set-row.sw.name-over:not(.wide-word) .set-label{position:relative;z-index:1}
  .set-row.sw.name-over:not(.wide-word) > .set-ctl.set-ctl.set-ctl{float:right;margin:0 0 .25rem .5rem}
  .set-row.sw.name-over:not(.wide-word) > .set-ctl.set-ctl.set-ctl:not(:has(.reset)){
    margin:calc((1.2em - var(--ctl)) / 2) 0 0 .5rem;
    shape-outside:inset(0 0 calc((var(--ctl) - 1.2em) / 2 + 3px) 0)} }
"""


@dataclass
class Outcome:
    changes: list[tuple[str, Any, Any]] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    posted: dict[str, str] = field(default_factory=dict)
    unsaved: list[str] = field(default_factory=list)


def group_keys(group: str) -> list[str]:
    return [k for k, spec in MANAGED_SETTINGS.items() if spec.group == group]


def label(key: str) -> str:
    return TEXT.get(key, (key, ""))[0]


def shown(spec: SettingSpec, value: Any) -> str:
    if spec.kind == "bool":
        return "On" if value else "Off"
    if spec.kind == "choice":
        if spec.labels and value in spec.choices:
            return spec.labels[spec.choices.index(value)]
        return str(value)
    if spec.kind == "text":
        return f"“{value}”" if value else "blank"
    if spec.key == "deck_sync_minutes" and value == 0:
        return "0 (off)"
    text = _number(value)
    if not spec.unit:
        return text
    return f"{text} {unit_word(spec.unit, value)}"


def unit_word(unit: str, value: Any) -> str:
    return unit[:-1] if str(value).strip() in ("1", "1.0") else unit


def apply_form(live: LiveSettings, data: Mapping[str, str], *, by: str) -> Outcome:
    out = Outcome()
    reset = data.get("reset")
    if reset:
        spec = MANAGED_SETTINGS.get(reset)
        if spec is None:
            out.errors["_"] = "That setting isn't one this page can change."
            return out
        _keep_unsaved(live, data, spec.group, reset, out)
        if live.locked(reset):
            out.errors[reset] = f"Set in your stack as {spec.env}, {STACK_LOCK_HOW}"
            return out
        before = live.get(reset)
        if needs_confirm(reset, before, spec.default) and data.get(f"confirm_{reset}") != "yes":
            what = "turning this off" if CONFIRM[reset][0] == "off" else "lowering this"
            out.errors[reset] = f"Tick the box below to confirm {what}."
            return out
        _unused_within_longest(live, [(reset, before, spec.default)], out)
        if out.errors:
            return out
        live.reset(reset, by=by)
        after = live.get(reset)
        if after != before:
            out.changes.append((reset, before, after))
        return out
    group = data.get("group", "")
    seen = page_read.read(data) or {}
    pending: list[tuple[str, Any, Any]] = []
    for key in group_keys(group):
        spec = MANAGED_SETTINGS[key]
        raw = data.get(f"v_{key}")
        if raw is None or live.locked(key):
            continue
        if _untouched(spec, raw, seen):
            continue
        out.posted[key] = raw
        try:
            value = spec.parse(raw)
        except SettingError as exc:
            out.errors[key] = f"{exc.message[:1].upper()}{exc.message[1:]}."
            continue
        before = live.get(key)
        if value != before:
            if key in seen and seen[key] != before:
                out.errors[key] = (
                    f"Changed in another place after this page was opened: it is now {shown(spec, before)}. "
                    "Save again to put yours in its place."
                )
                continue
            if needs_confirm(key, before, value) and data.get(f"confirm_{key}") != "yes":
                what = "turning this off" if CONFIRM[key][0] == "off" else "lowering this"
                out.errors[key] = f"Tick the box below to confirm {what}."
                continue
            pending.append((key, before, value))
    _unused_within_longest(live, pending, out)
    if out.errors:
        return out
    for key, before, value in pending:
        live.set(key, value, by=by)
        out.changes.append((key, before, value))
    return out


def _untouched(spec: SettingSpec, raw: str, seen: dict[str, Any]) -> bool:
    try:
        return spec.key in seen and spec.parse(raw) == seen[spec.key]
    except SettingError:
        return False


def _unused_within_longest(live: LiveSettings, pending: list[tuple[str, Any, Any]], out: Outcome) -> None:
    new = {key: value for key, _before, value in pending}
    unused_key, longest_key = "browser_session_ttl", "browser_session_max_age"
    if unused_key not in new and longest_key not in new:
        return
    unused_spec, longest_spec = MANAGED_SETTINGS[unused_key], MANAGED_SETTINGS[longest_key]
    unused = new[unused_key] * unused_spec.scale if unused_key in new else live.seconds(unused_key)
    longest = new[longest_key] * longest_spec.scale if longest_key in new else live.seconds(longest_key)
    if unused <= longest:
        return
    if unused_key in new:
        shown_longest = shown(longest_spec, longest / longest_spec.scale)
        out.errors[unused_key] = f"Must not be longer than “{label(longest_key)}” ({shown_longest})."
    else:
        shown_unused = shown(unused_spec, live.get(unused_key))
        out.errors[longest_key] = f"Must not be shorter than “{label(unused_key)}” ({shown_unused})."


def _keep_unsaved(live: LiveSettings, data: Mapping[str, str], group: str, reset: str, out: Outcome) -> None:
    seen = page_read.read(data) or {}
    for key in group_keys(group):
        raw = data.get(f"v_{key}")
        if key == reset or raw is None or live.locked(key) or _untouched(MANAGED_SETTINGS[key], raw, seen):
            continue
        try:
            same = MANAGED_SETTINGS[key].parse(raw) == live.get(key)
        except SettingError:
            same = False
        if not same:
            out.posted[key] = raw
            out.unsaved.append(key)


def save_label(title: str) -> str:
    first = title.split(" ", 1)[0]
    keep = first in ("Archidekt", "Scryfall", "Forge")
    return "Save " + (title if keep else title[:1].lower() + title[1:])


def _save_words(title: str) -> str:
    return (
        f"<span class='save-what'>{html.escape(save_label(title))}</span>"
        "<span class='save-app' aria-hidden='true'></span>"
    )


def unsaved_notice(keys: list[str], group: str) -> str:
    if not keys:
        return ""
    title = next((t for g, t, _i in GROUPS if g == group), "")
    names = ", ".join(f"“{label(k)}”" for k in keys)
    text = (
        f"Not saved yet: {names}. What you typed is still in the form; press “{save_label(title)}” to "
        "keep it."
    )
    return ui.notice(text, "warn", role="status")


SECTIONS = "sections"
BACK_TO_SECTIONS = (
    f"<p class='set-back'><a class='ui-cap' href='#{SECTIONS}'>{icon('back')}Back to the sections</a></p>"
)


def settings_body(
    live: LiveSettings,
    running: Any,
    *,
    csrf: str,
    who: Callable[[str | None], str],
    when: Callable[[int | None], str],
    outcome: Outcome | None = None,
    notice: str = "",
    focus: str | None = None,
    locked_only: bool = False,
) -> str:
    outcome = outcome or Outcome()
    rows = {d["key"]: d for d in live.describe()}
    locked_total = sum(1 for k in MANAGED_SETTINGS if live.locked(k))
    jump = [
        f"<a class='ui-chip' href='#g-{g}'>{html.escape(title)}</a>"
        for g, title, _intro in GROUPS
        if group_keys(g)
    ]
    if locked_total:
        jump.append(
            f"<a class='ui-chip lockchip' href='{'/admin/settings' if locked_only else '?locked=1'}' "
            f"role='button' aria-pressed='{'true' if locked_only else 'false'}'>{icon('lock')}Set in your "
            f"stack <span class='n'>{locked_total}</span></a>"
        )
    parts = [
        notice,
        f"<nav class='ui-chips set-nav' id='{SECTIONS}' tabindex='-1' aria-label='Setting groups'>"
        f"{''.join(jump)}</nav>",
    ]
    for group, title, intro in GROUPS:
        keys = group_keys(group)
        if not keys:
            continue
        fields = "".join(_row(live, rows[k], running, outcome, who, when) for k in keys)
        n_locked = sum(1 for k in keys if live.locked(k))
        editable = n_locked < len(keys)
        save = (
            f"<div class='set-save'><button type='submit' class='primary'>{_save_words(title)}"
            "</button><span class='ui-hint unsaved' aria-live='polite'></span></div>"
            if editable
            else "<p class='muted small set-save'>Every setting here is set in your stack.</p>"
        )
        form = (
            f"<form method='post' action='/admin/settings#g-{group}' novalidate>"
            f"{ui.ENTER_SAVES}<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
            f"<input type='hidden' name='group' value='{group}'>"
            f"{page_read.field({k: live.get(k) for k in keys if not live.locked(k)})}{fields}{save}</form>"
        )
        intro_html = f"<p class='ui-sub intro'>{html.escape(intro)}</p>"
        stack = label_html(f"{n_locked} set in your stack", "grey", "lock") if n_locked else ""
        if group in FOLDED:
            opened = focus == group or any(k in outcome.errors for k in keys) or (locked_only and n_locked)
            inner = (
                f"<details{' open' if opened else ''}><summary><span class='sum'>"
                f"<h2>{html.escape(title)}</h2>"
                f"<span class='ui-sub'>{len(keys)} setting{'' if len(keys) == 1 else 's'}</span>"
                f"{stack}</span>{icon('chev')}</summary>"
                f"{intro_html}{form}{BACK_TO_SECTIONS}</details>"
            )
        else:
            inner = f"<div class='gh'><h2>{html.escape(title)}</h2>{stack}</div>"
            inner += f"{intro_html}{form}{BACK_TO_SECTIONS}"
        parts.append(
            f"<section class='ui-card set-group{' has-locked' if n_locked else ''}' id='g-{group}' "
            f"aria-label='{html.escape(title)}'>{inner}</section>"
        )
    cls = "set-page only-locked" if locked_only else "set-page"
    return f"<div class='{cls}'>{''.join(parts)}</div>"


def _row(
    live: LiveSettings, d: dict[str, Any], running: Any, outcome: Outcome, who: Callable, when: Callable
) -> str:
    key = d["key"]
    spec = MANAGED_SETTINGS[key]
    name, help_text = TEXT.get(key, (key, ""))
    locked = d["source"] == "deployment"
    err = outcome.errors.get(key)
    value = outcome.posted.get(key, d["value"])
    help_id = f"h-{key}"
    described = f"{help_id} s-{key}" + (f" e-{key}" if err else "")
    control = _control(live, spec, value, locked=locked, described=described)
    if err:
        control = control.replace(f"id='f-{key}'", f"id='f-{key}' aria-invalid='true'", 1)
    src = _source(d, spec, running, who, when)
    reset = ""
    if d["source"] == "dashboard":
        reset = (
            f"<button type='submit' class='btn-plain reset' name='reset' value='{key}' formnovalidate>"
            f"Back to default ({html.escape(shown(spec, spec.default))})</button>"
        )
    marks = (label_html("After a restart", "grey", "refresh", cls="set-badge") if spec.restart else "") + (
        label_html("Set in your stack", "grey", "lock", cls="set-badge") if locked else ""
    )
    badges = f"<span class='set-badges'>{marks}</span>" if marks else ""
    title = (
        f"<span class='set-label' id='l-{key}'>{html.escape(name)}</span>"
        if spec.kind == "bool" or (spec.kind == "choice" and spec.labels)
        else f"<label class='set-label' for='f-{key}'>{html.escape(name)}</label>"
    )
    confirm = ""
    if key in CONFIRM and not locked and (CONFIRM[key][0] == "lower" or d["value"]):
        confirm = _confirm(spec, d["value"], outcome.posted.get(key))
    cls = "set-row ui-row" + (" sw" if spec.kind == "bool" else "") + (" bad" if err else "")
    ctl = f"<div class='set-ctl'>{control}{reset}</div>"
    sw_first = ctl if spec.kind == "bool" else ""
    return (
        f"<div class='{cls}{' locked' if locked else ''}' id='s-row-{key}'>{sw_first}"
        f"<div class='set-text'><div class='sl'>{title}{badges}</div>"
        + (
            f"<p class='set-help' id='{help_id}'>{html.escape(help_text)}</p>"
            if help_text
            else f"<span id='{help_id}' hidden></span>"
        )
        + (
            f"<span class='sr-only' id='s-{key}'>Default.</span>"
            if src == "Default."
            else f"<p class='set-src' id='s-{key}'>{src}</p>"
        )
        + (f"<p class='field-err' id='e-{key}' role='alert'>{html.escape(err)}</p>" if err else "")
        + "</div>"
        + ("" if sw_first else ctl)
        + f"{confirm}</div>"
    )


def _confirm(spec: SettingSpec, saved: Any, posted: str | None) -> str:
    key = spec.key
    rule = CONFIRM[key][0]
    what = "turning this off" if rule == "off" else "lowering this"
    said = ""
    if posted is not None:
        try:
            value = spec.parse(posted)
        except SettingError:
            value = saved
        if needs_confirm(key, saved, value):
            said = (
                "You turned this off."
                if rule == "off"
                else f"You lowered this from {shown(spec, saved)} to {shown(spec, value)}."
            )
    start = "on" if (rule == "off" and saved) else ("off" if rule == "off" else _plain(saved))
    return (
        f"<div class='set-confirm' role='group' aria-labelledby='c-{key}' data-confirm='{rule}' "
        f"data-from='{html.escape(start)}' data-unit='{html.escape(spec.unit or '')}'"
        f"{' data-shown' if said else ''}>"
        f"<p class='lead' id='c-{key}'{'' if said else ' hidden'}>{icon('alert')}<span>"
        f"<span class='said'>{html.escape(said)}</span> Tick the box below to confirm {what}.</span></p>"
        f"<label class='check'><input type='checkbox' name='confirm_{key}' value='yes'>"
        f"<span>{html.escape(CONFIRM[key][1])}</span></label></div>"
    )


def _source(d: dict[str, Any], spec: SettingSpec, running: Any, who: Callable, when: Callable) -> str:
    if d["source"] == "deployment":
        return (
            "<span class='set-lock'>Set in your stack as "
            f"<span class='glue shut'><code>{ui.whole_tokens(spec.env)}</code>,</span> "
            f"{STACK_LOCK_HOW}</span>"
        )
    if d["source"] == "dashboard":
        changed = d.get("changed") or {}
        text = f"Changed here by {who(changed.get('updated_by'))}, {when(changed.get('updated_at'))}."
    else:
        text = "Default."
    now = getattr(running, spec.key, d["value"])
    if spec.restart and now != d["value"]:
        value, uses = html.escape(shown(spec, d["value"])), html.escape(shown(spec, now))
        if d["source"] == "dashboard":
            text += f" Saved as {value}; the gateway uses {uses} until it restarts."
        else:
            text = f"Default: {value}. The gateway uses {uses} until it restarts."
    return text


def _control(live: LiveSettings, spec: SettingSpec, value: Any, *, locked: bool, described: str) -> str:
    key = spec.key
    dis = " disabled" if locked else ""
    name = f"v_{key}"
    if spec.kind == "bool":
        on = value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "on")
        return (
            f"<label class='switch set-sw'><input type='checkbox' id='f-{key}' name='{name}' value='on' "
            f"role='switch' aria-labelledby='l-{key}' aria-describedby='{described}'"
            f"{' checked' if on else ''}{dis}><span class='track'></span>"
            "<span class='w-on'>On</span><span class='w-off'>Off</span></label>"
            f"<input type='hidden' name='{name}' value='off'{dis}>"
        )
    if spec.kind == "choice" and spec.labels:
        opts = options_html(
            name,
            {c: html.escape(n) for c, n in zip(spec.choices, spec.labels, strict=True)},
            next((c for c in spec.choices if str(value).lower() == c.lower()), None),
            max_rows=int(live.get("auto_apply_max_rows")),
            big_rows=int(live.get("auto_big_edit_rows")),
            off=spec.choices if locked else (),
        )
        return (
            f"<fieldset class='set-choices mode-list' id='f-{key}' aria-labelledby='l-{key}' "
            f"aria-describedby='{described}'><legend>{html.escape(label(key))}</legend>{opts}</fieldset>"
        )
    if spec.kind == "choice":
        names = spec.labels or spec.choices
        opts = "".join(
            f"<option value='{html.escape(c)}'{' selected' if str(value).lower() == c.lower() else ''}>"
            f"{html.escape(n)}</option>"
            for c, n in zip(spec.choices, names, strict=True)
        )
        return f"<select id='f-{key}' name='{name}' aria-describedby='{described}'{dis}>{opts}</select>"
    if spec.kind == "text":
        return (
            f"<textarea id='f-{key}' name='{name}' class='oneline' rows='1' "
            f"maxlength='{spec.max_len}' autocomplete='off' spellcheck='false' "
            f"aria-describedby='{described}'{dis}>{html.escape(str(value or ''))}</textarea>"
        )
    step = "1" if spec.kind == "int" else "any"
    shown_value = value if isinstance(value, str) else (_plain(value))
    lo = "0" if spec.zero_ok else _plain(spec.lo)
    span = (
        f"0\u00a0(off), or {_number(spec.lo)}\u00a0to\u00a0{_number(spec.hi)}"
        if spec.zero_ok
        else f"{_number(spec.lo)}\u00a0to\u00a0{_number(spec.hi)}"
    )
    unit = (
        f"<span class='unit' id='u-{key}' data-many='{html.escape(spec.unit)}'>"
        f"{html.escape(unit_word(spec.unit, value))}</span>"
        if spec.unit
        else ""
    )
    unit_id = f" u-{key}" if spec.unit else ""
    return (
        f"<span class='ui-unit{' has-u' if spec.unit else ''}'>"
        f"<input type='number' id='f-{key}' name='{name}' "
        f"value='{html.escape(shown_value)}' min='{lo}' max='{_plain(spec.hi)}' step='{step}' "
        f"inputmode='{'numeric' if spec.kind == 'int' else 'decimal'}' autocomplete='off' "
        f"aria-describedby='{described}{unit_id} r-{key}'{dis}>{unit}</span>"
        f"<p class='range' id='r-{key}'>Allowed: {html.escape(span)}</p>"
    )


def _plain(value: Any) -> str:
    if value is None:
        return ""
    return str(int(value)) if float(value).is_integer() else str(value)


def change_line(detail: Any) -> str | None:
    if not isinstance(detail, dict) or detail.get("key") not in MANAGED_SETTINGS:
        return None
    spec = MANAGED_SETTINGS[detail["key"]]
    return f"{label(spec.key)}: {shown(spec, detail.get('previous'))} → {shown(spec, detail.get('value'))}"


def changes_notice(changes: list[tuple[str, Any, Any]]) -> str:
    if not changes:
        return ui.notice("Nothing to save: no setting was changed.", "ok", role="status")
    items = []
    for key, before, after in changes:
        spec = MANAGED_SETTINGS[key]
        later = " (after a restart)" if spec.restart else ""
        items.append(
            f"<li><b>{html.escape(label(key))}</b>: {html.escape(shown(spec, before))} "
            f"→ {html.escape(shown(spec, after))}{later}</li>"
        )
    return (
        "<div class='notice ok' role='status'><p class='b set-saved'>Saved.</p>"
        f"<ul class='set-saved'>{''.join(items)}</ul></div>"
    )
