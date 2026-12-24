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
    return [f for f in (info or {}).get("folders", []) if not f.get("backup")]


def resolve_folder(info: dict[str, Any] | None, raw: str) -> int | None:
    raw = (raw or "").strip()
    if not raw or info is None:
        return None
    shown = [f for f in visible_folders(info) if f["depth"] > 0]
    if re.fullmatch(r"[0-9]{1,12}", raw):
        return next((f["id"] for f in shown if f["id"] == int(raw)), None)
    return next((f["id"] for f in shown if f["name"] == raw), None)


def sort_decks(rows: list[dict[str, Any]], order: str, direction: str = "auto") -> list[dict[str, Any]]:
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
    picked = [v.upper() for v in (qp.getlist("c") if hasattr(qp, "getlist") else [])]
    colors = "".join(c for c in "WUBRGC" if c in picked)
    return {
        "direction": qp.get("dir") if qp.get("dir") in dict(DIRECTIONS) else "auto",
        "colors": colors,
        "colour_mode": qp.get("cm") if qp.get("cm") in dict(DECK_COLOUR_MODES) else "incl",
        "fmt": (qp.get("format") or "").strip()[:40],
        "show": "packages" if qp.get("show") == "packages" else "",
    }


def filter_params(
    q: str, order: str, view: str, folder: str, filters: dict[str, str]
) -> list[tuple[str, str]]:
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
    crumbs: list[tuple[int | None, str]] = field(default_factory=list)
    folders: list[dict[str, Any]] = field(default_factory=list)
    decks: list[dict[str, Any]] = field(default_factory=list)
    searching: bool = False
    filtered: bool = False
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
        return slug.casefold() == fmt.casefold() or format_label(slug).casefold() == fmt.casefold()

    level = Level(searching=bool(needle) or filtered, filtered=filtered, total=len(rows))
    if info is None:
        level.tree = not rows
        level.decks = sort_decks([d for d in rows if keep(d)], order, direction)
        return level
    root = info["root_id"]
    every = info.get("folders", [])
    hidden = {f["id"] for f in every if f.get("backup")}
    shown = [f for f in visible_folders(info) if f["depth"] > 0]
    by_id = {f["id"]: f for f in shown}

    def home(d: dict[str, Any]) -> int | None:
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
    if needle or filtered:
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
            d["folder"] = None
            decks.append(d)
    level.decks = sort_decks(decks, order, direction)
    return level


def _folder_key(f: dict[str, Any]) -> tuple[str, str]:
    return (f["name"].casefold(), f["name"])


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
    ic = (
        f"<span class='ic lock' title='Private folder'>{icon('lock')}"
        "<span class='sr-only'>Private</span></span>"
        if t["private"]
        else f"<span class='ic'>{icon('folder')}</span>"
    )
    where = f"<span class='where' title='{esc(t['where'])}'>In {esc(t['where'])}</span>" if t["where"] else ""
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
    out = (breadcrumb_html(level, order=order) if crumb else "") + folder_head_html(level)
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
    quiet = (
        " class='sr-only'" if level.current is not None and not level.folders and heading == "Decks" else ""
    )
    out += (
        "<section class='fv-area' aria-labelledby='fv-decks'>"
        f"<{hx} id='fv-decks'{quiet}>{heading}</{hx}>{listing}</section>"
    )
    return out


FOLDER_CSS = """
.dkhead{margin:0 0 12px}
.dkhead .dkrow{margin:0 0 12px}
.dkhead .hubbar{margin:0}
.spanel .fgrid > .showf{--gw:14.286em}
ul.decklist li.deck.sh-off{display:none}
ul.decklist .deck.pkg .thumb .ini svg.i{width:3.5rem;height:3.5rem;color:rgba(255,255,255,.45);
  stroke-width:1.6}
ul.decklist.list .deck.pkg .thumb .ini svg.i{width:1.6rem;height:1.6rem}
ul.decklist .info .fmt .ui-lbl{min-height:20px;font-size:.78rem;padding:0 .45rem 0 .35rem;vertical-align:-5px}
ul.decklist .deck.pkg-extra .info.plain{min-height:75px}
#pk-note{margin:0 0 8px}
#pk-note[hidden]{display:none}
.crumbs{margin:0 0 8px}
.crumbs ol{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .4rem;margin:0;padding:0;list-style:none;
  font-size:1.05rem}
.crumbs li{display:inline-flex;align-items:center;gap:.4rem;min-width:0;max-width:100%}
.crumbs li + li::before{content:'›';color:var(--text-muted)}
.crumbs a{overflow-wrap:break-word}
.fv-head{margin:0 0 10px;min-height:0}
.fv-head h2{min-width:0;overflow-wrap:break-word}
.fv-area{margin:0 0 14px}
.fv-area > :is(h2,h3) .ui-sub{font-size:1rem;font-weight:400;margin:0}
.fv-area > h3{margin:0 0 .5rem}
.fv-area .empty{margin:0;color:var(--text-muted)}
.fv-area ul.decklist{margin-bottom:0}
ul.folderlist{display:grid;gap:10px;margin:0}
ul.folderlist.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr))}
ul.folderlist.list{grid-template-columns:minmax(0,1fr);gap:.5rem}
ul.folderlist .folder,ul.folderlist .folder a,ul.folderlist .text{min-width:0}
ul.folderlist .folder a{display:flex;align-items:center;gap:.75rem;min-height:64px;
  padding:.65rem calc(var(--ctl) + .85rem) .65rem .85rem;
  border:1px solid var(--border);border-radius:var(--radius-panel);background:var(--surface);
  color:var(--text);
  text-decoration:none}
ul.folderlist.list .folder a{min-height:52px}
ul.folderlist .folder a{height:100%;box-sizing:border-box}
ul.folderlist .folder{container-type:inline-size}
ul.folderlist .folder a.wide-word .ic{display:none}
@container (min-width:421px) and (max-width:30em){
  ul.folderlist .folder a.wide-word{flex-wrap:wrap;align-content:center}
  ul.folderlist .folder a.wide-word .text{flex:1 1 100%}
  ul.folderlist .folder a.wide-word .ic{display:inline-flex} }
@container (max-width:16em){
  ul.folderlist .folder a{flex-wrap:wrap;align-content:center}
  ul.folderlist .folder a .text{flex:1 1 100%}
  ul.folderlist .folder a.wide-word .ic{display:inline-flex} }
ul.folderlist .folder a:hover{border-color:var(--text-muted)}
ul.folderlist .folder a:hover .name{text-decoration:underline}
ul.folderlist .folder a:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
ul.folderlist .ic{flex:none;display:inline-flex;align-items:center;justify-content:center;width:2.4rem;
  height:2.4rem;border-radius:6px;background:var(--orange-tint);color:var(--orange-text,var(--text));
  font-size:1.25rem}
ul.folderlist .text{display:flex;flex-direction:column;gap:.1rem;flex:1}
ul.folderlist .name{font-weight:700;overflow-wrap:break-word;line-height:1.25}
ul.folderlist .sub,ul.folderlist .where{font-size:.86rem;color:var(--text-muted);overflow-wrap:break-word}
"""
