"""My decks by folder (0.7.28, ALIGNMENT §6): one level of the member's Archidekt folder tree at a
time, its subfolders in a "Folders" area above the decks directly in it, with a breadcrumb back
up. Folders are always A to Z; a tile shows the name, how many decks and subfolders are
directly inside, and a lock when the folder is private; empty folders show. The deck
filter searches every deck from any level and says which folder each match is in. The
gateway's backup folder, and anything inside it, never shows.

The tree comes from decks.DeckService.folder_view (cached like the deck list); the deck rows carry
their folder's id (archidekt.list_row ``folder_id``). A deck whose folder is not in the tree (the
tree was cut at MAX_FOLDERS, or changed since it was read) is shown at the top level, so no deck
is ever out of reach. When the tree can't be read, every deck is listed flat with a notice."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from . import ui
from .archidekt import format_label
from .deckpage import deck_list_html
from .searchpanel import DECK_COLOUR_MODES, DIRECTIONS, colour_match
from .theme import esc, icon

SEP = " › "

FOLDERS_UNREADABLE = "Your folders couldn't be read from Archidekt right now, so every deck is listed here."


def visible_folders(info: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The folders a member is shown: everything but the gateway's backup folder and what is
    inside it (decks.DeckService._flatten_folders marks them ``backup``), root first."""
    return [f for f in (info or {}).get("folders", []) if not f.get("backup")]


def resolve_folder(info: dict[str, Any] | None, raw: str) -> int | None:
    """The folder ``?folder=`` names: its id (digits), or for an address from before 0.7.28 the
    first shown folder of that name. None is the top level (also for an unknown or hidden one)."""
    raw = (raw or "").strip()
    if not raw or info is None:
        return None
    shown = [f for f in visible_folders(info) if f["depth"] > 0]
    if re.fullmatch(r"[0-9]{1,12}", raw):
        return next((f["id"] for f in shown if f["id"] == int(raw)), None)
    return next((f["id"] for f in shown if f["name"] == raw), None)


def sort_decks(rows: list[dict[str, Any]], order: str, direction: str = "auto") -> list[dict[str, Any]]:
    """The deck order the toolbar asks for (the list arrives newest change first). ``direction``
    "auto" is each order's own way (names A to Z, dates newest first); "asc" and "desc" force one."""
    rows = list(rows)
    if order == "name":
        rows.sort(key=lambda d: str(d.get("name", "")).lower())
        natural = "asc"
    elif order == "created":
        rows.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        natural = "desc"
    elif order == "format":
        rows.sort(key=lambda d: (str(d.get("format_name") or ""), str(d.get("name", "")).lower()))
        natural = "asc"
    else:
        rows.sort(key=lambda d: str(d.get("updated_at") or ""), reverse=True)
        natural = "desc"
    if direction in ("asc", "desc") and direction != natural:
        rows.reverse()
    return rows


def read_filters(qp: Any) -> dict[str, str]:
    """The deck list's filters beyond the name, order and view, each limited to its known values:
    the sort direction (``dir``), the colours (``c``, repeated) with how they match (``cm``), the
    format (``format``, a format name) and Show (``show``: "" for decks and packages, decks or
    packages; the browser applies it, static/decks.js, since which decks are packages is read
    after the list is drawn)."""
    picked = [v.upper() for v in (qp.getlist("c") if hasattr(qp, "getlist") else [])]
    colors = "".join(c for c in "WUBRGC" if c in picked)
    return {
        "direction": qp.get("dir") if qp.get("dir") in dict(DIRECTIONS) else "auto",
        "colors": colors,
        "colour_mode": qp.get("cm") if qp.get("cm") in dict(DECK_COLOUR_MODES) else "incl",
        "fmt": (qp.get("format") or "").strip()[:40],
        # the switch at the top of My decks: "" your decks, "packages" your card packages
        "show": "packages" if qp.get("show") == "packages" else "",
    }


def filter_params(
    q: str, order: str, view: str, folder: str, filters: dict[str, str]
) -> list[tuple[str, str]]:
    """The deck list's address parameters for these controls, the defaults left out."""
    params: list[tuple[str, str]] = []
    if q:
        params.append(("q", q))
    if order and order != "updated":
        params.append(("order", order))
    if filters.get("direction", "auto") != "auto":
        params.append(("dir", filters["direction"]))
    params.extend(("c", c) for c in filters.get("colors", ""))
    if filters.get("colors") and filters.get("colour_mode", "incl") != "incl":
        params.append(("cm", filters["colour_mode"]))
    if filters.get("fmt"):
        params.append(("format", filters["fmt"]))
    if filters.get("show"):
        params.append(("show", filters["show"]))
    if view and view != "grid":
        params.append(("view", view))
    if folder:
        params.append(("folder", folder))
    return params


@dataclass
class Level:
    """What My decks shows: ``crumbs`` [(folder id or None for the top, name)], the ``folders``
    tiles, the ``decks``, ``searching`` (a name filter: every level), ``tree`` False when the
    folder tree could not be read (a flat list), ``current`` the open folder (None: the top)."""

    crumbs: list[tuple[int | None, str]] = field(default_factory=list)
    folders: list[dict[str, Any]] = field(default_factory=list)
    decks: list[dict[str, Any]] = field(default_factory=list)
    searching: bool = False
    filtered: bool = False  # a colour or format filter (every level, like a name)
    tree: bool = True
    current: dict[str, Any] | None = None
    total: int = 0


def arrange(
    rows: list[dict[str, Any]],
    info: dict[str, Any] | None,
    *,
    folder_id: int | None,
    q: str,
    order: str,
    direction: str = "auto",
    colors: str = "",
    colour_mode: str = "incl",
    fmt: str = "",
    show: str = "",
) -> Level:
    """One level of My decks from the member's decks (backups already left out) and folder tree.
    A name, a colour or a format filter searches every folder. ``show`` (decks or packages only)
    is kept for the address; the browser applies it once it knows the member's packages."""
    needle = q.strip().casefold()
    filtered = bool(colors or fmt)

    def keep(d: dict[str, Any]) -> bool:
        if needle and needle not in str(d.get("name", "")).casefold():
            return False
        if colors and not colour_match(d.get("colors"), colors, colour_mode):
            return False
        if not fmt:
            return True
        slug = str(d.get("format_name") or "")
        # the drop-down sends the format's slug; a link from before it may still carry its name
        return slug.casefold() == fmt.casefold() or format_label(slug).casefold() == fmt.casefold()

    level = Level(searching=bool(needle) or filtered, filtered=filtered, total=len(rows))
    if info is None:  # no tree: every deck, flat, as before 0.7.28 (with no decks, nothing to say)
        level.tree = not rows
        level.decks = sort_decks([d for d in rows if keep(d)], order, direction)
        return level
    root = info["root_id"]
    every = info.get("folders", [])
    hidden = {f["id"] for f in every if f.get("backup")}
    shown = [f for f in visible_folders(info) if f["depth"] > 0]
    by_id = {f["id"]: f for f in shown}

    def home(d: dict[str, Any]) -> int | None:
        """The shown folder a deck sits in; None for the top level (and a folder not in the tree)."""
        fid = d.get("folder_id")
        if fid is None or fid == root or fid not in by_id:
            return None
        return fid

    rows = [d for d in rows if d.get("folder_id") not in hidden]
    level.total = len(rows)

    def path(fid: int | None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while fid is not None and fid in by_id and len(out) < 64:
            out.append(by_id[fid])
            fid = by_id[fid]["parent"]
        return list(reversed(out))

    decks_in: dict[int | None, int] = {}
    for d in rows:
        decks_in[home(d)] = decks_in.get(home(d), 0) + 1
    subs_in: dict[int | None, int] = {}
    for f in shown:
        parent = None if f["parent"] == root else f["parent"]
        subs_in[parent] = subs_in.get(parent, 0) + 1

    def tile(f: dict[str, Any], *, with_path: bool) -> dict[str, Any]:
        where = SEP.join(p["name"] for p in path(f["parent"])) if with_path else ""
        return {
            "id": f["id"],
            "name": f["name"],
            "private": bool(f.get("private")),
            "decks": decks_in.get(f["id"], 0),
            "subfolders": subs_in.get(f["id"], 0),
            "where": where,
        }

    current = by_id.get(folder_id) if folder_id is not None else None
    level.current = current
    level.crumbs = [(None, "Decks")] + [
        (p["id"], p["name"]) for p in path(current["id"] if current else None)
    ]
    if needle or filtered:  # every level, each match with the folder it is in
        found = [f for f in shown if needle and needle in f["name"].casefold()]
        level.folders = [tile(f, with_path=True) for f in sorted(found, key=_folder_key)]
        decks = []
        for d in rows:
            if keep(d):
                d = dict(d)
                fid = home(d)
                d["folder"] = SEP.join(p["name"] for p in path(fid)) if fid is not None else None
                decks.append(d)
        level.decks = sort_decks(decks, order, direction)
        return level
    here = current["id"] if current else None
    kids = [f for f in shown if (None if f["parent"] == root else f["parent"]) == here]
    level.folders = [tile(f, with_path=False) for f in sorted(kids, key=_folder_key)]
    decks = []
    for d in rows:
        if home(d) == here:
            d = dict(d)
            d["folder"] = None  # every deck here is in this folder: the breadcrumb says which
            decks.append(d)
    level.decks = sort_decks(decks, order, direction)
    return level


def _folder_key(f: dict[str, Any]) -> tuple[str, str]:
    return (f["name"].casefold(), f["name"])


# -- HTML ------------------------------------------------------------------------------------------


def level_href(folder_id: int | None, *, order: str) -> str:
    params = []
    if folder_id is not None:
        params.append(("folder", str(folder_id)))
    if order and order != "updated":
        params.append(("order", order))
    return "/decks" + (f"?{urlencode(params)}" if params else "")


def _count_text(decks: int, subfolders: int) -> str:
    bits = []
    if decks:
        bits.append(f"{decks} deck{'' if decks == 1 else 's'}")
    if subfolders:
        bits.append(f"{subfolders} folder{'' if subfolders == 1 else 's'}")
    return " · ".join(bits) if bits else "Empty"


def breadcrumb_html(level: Level, *, order: str) -> str:
    """The way back from the open folder, over its heading (folder_head_html). One level down it
    is the standard way back ("Decks"); deeper, Decks › Commander: every folder above as a grey
    capsule, the "›" drawn by the item of the name it leads to, so a wrapped trail never leaves
    one alone at a line's end. The open folder is not in the trail: it is the heading."""
    if level.current is None:
        return ""
    above = level.crumbs[:-1]
    if len(above) == 1:
        fid, name = above[0]
        return ui.back_link(name, level_href(fid, order=order))
    items = [
        f"<li><a class='ui-cap' href='{esc(level_href(fid, order=order))}'>{esc(name)}</a></li>"
        for fid, name in above
    ]
    return f"<nav class='crumbs' aria-label='Folder path'><ol>{''.join(items)}</ol></nav>"


def folder_head_html(level: Level) -> str:
    """The open folder as its section's heading, with what it holds ("3 decks · 1 folder"). A
    search looks in every folder, so its matches are not this folder's count: none is said."""
    if level.current is None:
        return ""
    count = (
        ""
        if level.searching
        else f" <span class='ui-sub'>{esc(_count_text(len(level.decks), len(level.folders)))}</span>"
    )
    return f"<div class='list-head fv-head'><h2 id='fv-here'>{esc(level.current['name'])}{count}</h2></div>"


def folder_tile_html(t: dict[str, Any], *, order: str) -> str:
    counts = _count_text(t["decks"], t["subfolders"])
    # a private folder shows a lock in place of the folder icon, so the tile's end stays clear
    # for its ⋮
    ic = (
        f"<span class='ic lock' title='Private folder'>{icon('lock')}"
        "<span class='sr-only'>Private</span></span>"
        if t["private"]
        else f"<span class='ic'>{icon('folder')}</span>"
    )
    where = f"<span class='where' title='{esc(t['where'])}'>In {esc(t['where'])}</span>" if t["where"] else ""
    # the tile's ⋮: static/menus.js opens the folder's menu from it (and from a right-click, a
    # press and hold or Shift+F10 on the tile); the tile itself stays a link. The gateway's backup
    # folder is never listed here (visible_folders); were it, its menu offers no Move or Delete.
    kebab = (
        f"<button type='button' class='kebab' aria-label='Menu for {esc(t['name'])}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</button>"
    )
    backup = " data-backup" if t.get("backup") else ""
    return (
        f"<li class='folder' data-folder-id='{esc(str(t['id']))}' data-folder-name='{esc(t['name'])}' "
        f"data-decks='{int(t.get('decks') or 0)}'"
        f"{backup}>"
        f"<a href='{esc(level_href(t['id'], order=order))}'>{ic}"
        f"<span class='text'><span class='name' title='{esc(t['name'])}'>{esc(t['name'])}</span>"
        f"<span class='sub'>{esc(counts)}</span>{where}</span></a>{kebab}</li>"
    )


def level_html(
    level: Level,
    *,
    covers: dict[str, dict[str, Any]] | None,
    q: str,
    view: str,
    order: str,
    tick: bool = False,
    crumb: bool = True,
) -> str:
    """The breadcrumb, the Folders area (when there are folders to show) and the Decks area.
    ``tick``: Select's tick boxes on the deck tiles (deck_bulk.py). ``crumb``: False when the page
    draws the way back itself, at its top above the title as every page does (C5 of the 0.7.48
    round 2: it sat under the filter panel); a list sent to decks.js keeps it and the script
    moves it there."""
    out = (breadcrumb_html(level, order=order) if crumb else "") + folder_head_html(level)
    # inside a folder its name is the section's heading, and the areas are its sub-headings
    hx = "h3" if level.current is not None else "h2"
    if not level.tree:
        out += f"<p class='notice'>{esc(FOLDERS_UNREADABLE)}</p>"
    if level.folders:
        tiles = "".join(folder_tile_html(t, order=order) for t in level.folders)
        out += (
            "<section class='fv-area' aria-labelledby='fv-folders'>"
            f"<{hx} id='fv-folders'>Folders <span class='ui-sub'>{len(level.folders)}</span></{hx}>"
            f"<ul class='plain folderlist {esc(view)}'>{tiles}</ul></section>"
        )
    if level.decks:
        listing = deck_list_html(level.decks, covers=covers, q=q, view=view, own=True, tick=tick)
    elif level.searching and q:
        listing = f"<p class='empty'>No decks matching “{esc(q)}” in any folder.</p>"
    elif level.searching:
        listing = "<p class='empty'>No decks match these filters in any folder.</p>"
    elif level.current is not None:
        listing = (
            "<p class='empty'>No decks in this folder.</p>"
            if level.folders
            else "<p class='empty'>This folder is empty.</p>"
        )
    else:
        listing = (
            "<p class='empty'>No decks yet. Create one with New deck, or ask your assistant to propose a "
            "new deck.</p>"
        )
    heading = f"Decks matching “{esc(q)}”" if q else "Matching decks" if level.searching else "Decks"
    # no count beside it: the results bar above already says "4 decks" (the folders' count stays,
    # since that bar counts decks only)
    # a folder with no folders in it holds only decks, as its heading's count says: "Decks" is
    # for screen readers there (static/decks.js still names the area through it)
    quiet = (
        " class='sr-only'" if level.current is not None and not level.folders and heading == "Decks" else ""
    )
    out += (
        "<section class='fv-area' aria-labelledby='fv-decks'>"
        f"<{hx} id='fv-decks'{quiet}>{heading}</{hx}>{listing}</section>"
    )
    return out


FOLDER_CSS = """
/* My decks' head (ui.page_head's look): the title, Decks, with New deck, New folder and New package
   at its end (they wrap under it whole and evenly, .phead), then the switch (My decks or
   Packages) under it in the middle, full width on a phone (the shared .hubseg rule) */
.dkhead{margin:0 0 12px}
.dkhead .dkrow{margin:0 0 12px}
.dkhead .hubbar{margin:0}
/* My decks' Show filter (Decks and packages, Decks only, Packages only), the package tiles
   static/decks.js marks (the package icon in place of the initial, a Package label in the
   detail line) and the tiles it hides */
.spanel .fgrid > .showf{--gw:14.286em}
ul.decklist li.deck.sh-off{display:none}
ul.decklist .deck.pkg .thumb .ini svg.i{width:3.5rem;height:3.5rem;color:rgba(255,255,255,.45);
  stroke-width:1.6}
ul.decklist.list .deck.pkg .thumb .ini svg.i{width:1.6rem;height:1.6rem}
ul.decklist .info .fmt .ui-lbl{min-height:20px;font-size:.78rem;padding:0 .45rem 0 .35rem;vertical-align:-5px}
ul.decklist .deck.pkg-extra .info.plain{min-height:75px}
#pk-note{margin:0 0 8px}
#pk-note[hidden]{display:none}
/* My decks by folder (folderview.py): breadcrumb, then the Folders and Decks areas, each a
   heading with its count over the tiles (8 px inside a group, 12 to 16 px between) */
.crumbs{margin:0 0 8px}
.crumbs ol{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .4rem;margin:0;padding:0;list-style:none;
  font-size:1.05rem}
.crumbs li{display:inline-flex;align-items:center;gap:.4rem;min-width:0;max-width:100%}
.crumbs li + li::before{content:'›';color:var(--text-muted)}
.crumbs a{overflow-wrap:break-word}
/* the open folder: its section's heading under the filter panel (the way back is at the page's
   top since C5 of the 0.7.48 round 2), its count beside its name; the panel's own 14 px is the
   gap above it, with no capsule to make room for (min-height) */
.fv-head{margin:0 0 10px;min-height:0}
.fv-head h2{min-width:0;overflow-wrap:break-word}
.fv-area{margin:0 0 14px}
/* the areas' headings are the standard h2; the folders' count beside its word, as a list's
   heading has it (ui.list_head) */
.fv-area > :is(h2,h3) .ui-sub{font-size:1rem;font-weight:400;margin:0}
.fv-area > h3{margin:0 0 .5rem}
.fv-area .empty{margin:0;color:var(--text-muted)}
.fv-area ul.decklist{margin-bottom:0}
ul.folderlist{display:grid;gap:10px;margin:0}
/* the tiles share the row's width: no empty tracks beside a folder name cut to two lines (loop
   pass 1, P3.1); the clamp stays the last resort, the whole name in the title */
ul.folderlist.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr))}
ul.folderlist.list{grid-template-columns:minmax(0,1fr);gap:.5rem}
ul.folderlist .folder,ul.folderlist .folder a,ul.folderlist .text{min-width:0}
/* the right padding keeps the tile's ⋮ (menus.py, absolute at the row's end) off the name */
ul.folderlist .folder a{display:flex;align-items:center;gap:.75rem;min-height:64px;
  padding:.65rem calc(var(--ctl) + .85rem) .65rem .85rem;
  border:1px solid var(--border);border-radius:var(--radius-panel);background:var(--surface);
  color:var(--text);
  text-decoration:none}
/* (C12 of the 0.7.48 round 2: folder rows were grey-filled under the bordered deck rows of the same
   list; one row look, the panel's) */
ul.folderlist.list .folder a{min-height:52px}
/* the tile fills its row's height: folders side by side are drawn one height (pass 4, item 26: a
   one-line name's tile 10 px shorter than its two-line neighbour's) */
ul.folderlist .folder a{height:100%;box-sizing:border-box}
/* a tile too narrow for its name's words (a phone at large text) leaves its folder icon out, so a
   word is never broken across two lines (0.7.48 round 2: "Commander" broken at 200%) */
ul.folderlist .folder{container-type:inline-size}
@container (max-width:16em){ ul.folderlist .folder a .ic{display:none} }
/* ... and where the name's longest word does not fit beside it (static/topbar.js wide-word:
   "Archiveddecksnolongerplayedbutkeptforreference" broke beside the icon on an open Fold; loop
   pass 5, P20) */
ul.folderlist .folder a.wide-word .ic{display:none}
ul.folderlist .folder a:hover{border-color:var(--text-muted)}
ul.folderlist .folder a:hover .name{text-decoration:underline}
ul.folderlist .folder a:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
ul.folderlist .ic{flex:none;display:inline-flex;align-items:center;justify-content:center;width:2.4rem;
  height:2.4rem;border-radius:6px;background:var(--orange-tint);color:var(--orange-text,var(--text));
  font-size:1.25rem}
ul.folderlist .text{display:flex;flex-direction:column;gap:.1rem;flex:1}
/* a folder's name takes up to two lines before its "…", as a deck tile's does (C9 of the 0.7.48
   round 2: one line cut a name to about 9 letters in a tile with room for more) */
ul.folderlist .name{font-weight:700;overflow-wrap:break-word;line-height:1.25}  /* whole (Q3) */
ul.folderlist .sub,ul.folderlist .where{font-size:.86rem;color:var(--text-muted);overflow-wrap:break-word}
"""
