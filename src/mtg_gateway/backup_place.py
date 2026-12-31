from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from .decks import DeckError, settled
from .digits import is_digits

if TYPE_CHECKING:
    from .decks import DeckService

ACTIONS = ("backup_top", "backup_rename")
OK_WORDS = {
    "backup_moved": "The backup folder is at your top level now.",
    "backup_renamed": (
        "The folder is renamed. The next backup copy goes into a new backup folder at your top level."
    ),
    "backup_same": "Nothing to change: it is already like that.",
}


def roots(decks: DeckService, sub: str, info: dict[str, Any]) -> list[dict[str, Any]]:
    recorded = decks.db.backup_folder_ids(sub)
    by_id = {f["id"]: f for f in info["folders"]}
    out: list[dict[str, Any]] = []
    for f in info["folders"]:
        if not f["depth"]:
            continue
        parent = by_id.get(f["parent"])
        current = bool(f.get("backup")) and not (parent and parent.get("backup"))
        if not current and not (f["id"] in recorded and not f.get("backup")):
            continue
        path: list[str] = []
        up = parent
        while up is not None and up["depth"]:
            path.insert(0, up["name"])
            up = by_id.get(up["parent"])
        out.append({**f, "current": current, "top": f["depth"] == 1, "path": path})
    return out


def in_the_way(decks: DeckService, sub: str, info: dict[str, Any], folder_id: int) -> int | None:
    below: set[int] = set()
    parents = {int(folder_id)}
    for f in info["folders"]:
        if f["parent"] in parents:
            below.add(f["id"])
            parents.add(f["id"])
    return next((r["id"] for r in roots(decks, sub, info) if r["id"] in below), None)


async def _root(decks: DeckService, sub: str, folder_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    info = await decks.folders(sub)
    found = next((r for r in roots(decks, sub, info) if r["id"] == int(folder_id)), None)
    if found is None:
        raise DeckError(
            "not_found", "That is not one of the gateway's backup folders on your Archidekt account."
        )
    return info, found


async def move_to_top(decks: DeckService, sub: str, folder_id: int) -> dict[str, Any]:
    decks._writes_switch()
    info, folder = await _root(decks, sub, folder_id)
    if folder["top"]:
        return {**folder, "changed": False}
    decks._not_being_deleted(sub, folder["id"], moving=True)
    root = int(info["root_id"])
    if any(
        f["depth"] == 1 and f["id"] != folder["id"] and f["name"].casefold() == folder["name"].casefold()
        for f in info["folders"]
    ):
        raise DeckError(
            "invalid",
            f"There is already a folder called “{folder['name']}” at your top level, so this one can't go "
            "there too. Rename this one first, then move it.",
        )
    if folder["current"]:
        decks.db.record_backup_folder(sub, folder["id"])
    await decks._call(
        sub,
        lambda token, *_: decks.client.mass_update(
            token, [{"type": "folder", "id": folder["id"], "patch": {"parentFolder": root}}]
        ),
    )
    _after, now = await settled(
        lambda: decks._folder_in(sub, folder["id"]), lambda seen: seen[1]["parent"] != root
    )
    ok = now["parent"] == root
    decks._audit("folder_moved", sub=sub, detail={"folder_id": folder["id"], "backup": True, "verified": ok})
    if not ok:
        raise DeckError("verify_mismatch", "Archidekt accepted the request but the folder did not move.")
    return {**now, "changed": True}


async def rename(decks: DeckService, sub: str, folder_id: int, name: Any) -> dict[str, Any]:
    decks._writes_switch()
    clean = decks._folder_name(name)
    info, folder = await _root(decks, sub, folder_id)
    if folder["name"] == clean:
        return {**folder, "changed": False}
    decks._not_being_deleted(sub, folder["id"], moving=True)
    decks._not_the_backup_name(clean, folder["depth"])
    if any(
        f["parent"] == folder["parent"]
        and f["id"] != folder["id"]
        and f["name"].casefold() == clean.casefold()
        for f in info["folders"]
    ):
        raise DeckError("invalid", f"There is already a folder called “{clean}” there.")
    decks.db.record_backup_folder(sub, folder["id"])
    await decks._call(
        sub,
        lambda token, *_: decks.client.mass_update(
            token, [{"type": "folder", "id": folder["id"], "patch": {"name": clean}}]
        ),
    )
    _after, now = await settled(
        lambda: decks._folder_in(sub, folder["id"]), lambda seen: seen[1]["name"] != clean
    )
    ok = now["name"] == clean
    decks._audit(
        "folder_renamed", sub=sub, detail={"folder_id": folder["id"], "backup": True, "verified": ok}
    )
    if not ok:
        raise DeckError(
            "verify_mismatch", "Archidekt accepted the request but the folder's name did not change."
        )
    return {**now, "changed": True}


async def post(decks: DeckService, sub: str, action: str, data: dict[str, Any]) -> str:
    raw = str(data.get("folder_id") or "")
    if not is_digits(raw):
        raise DeckError("invalid", "Pick a backup folder.")
    if action == "backup_top":
        out = await move_to_top(decks, sub, int(raw))
        return "backup_moved" if out["changed"] else "backup_same"
    out = await rename(decks, sub, int(raw), data.get("name"))
    return "backup_renamed" if out["changed"] else "backup_same"


def _where(r: dict[str, Any]) -> str:
    if r["top"]:
        return "at your top level"
    return "inside “" + " › ".join(html.escape(p) for p in r["path"]) + "”"


async def card_html(
    decks: DeckService, sub: str, csrf_in: str, *, ok: str | None = None, error: str = ""
) -> str:
    from . import ui

    if not decks.status(sub)["linked"]:
        return (
            "<div class='card' id='backups'><p>Link your Archidekt account first: the backup folder is "
            f"on Archidekt.</p><div class='ui-actions form-save'>"
            f"{ui.button_link('Link Archidekt', '/account/details/archidekt', kind='primary')}</div></div>"
        )
    name = html.escape(decks.backup_folder)
    on = bool(decks.live.get("archidekt_backups"))
    lead = (
        f"<p>Before the gateway applies a change to one of your decks, it keeps a private copy of the deck "
        f"in the folder “{name}” on Archidekt.</p>"
        if on
        else f"<p>Backup copies on Archidekt are switched off on this gateway. Copies made before stay "
        f"in the folder “{name}”.</p>"
    )
    notice = ""
    if ok in OK_WORDS:
        notice = f"<div class='notice ok' role='status'>{html.escape(OK_WORDS[ok])}</div>"
    elif error:
        notice = f"<div class='notice error' role='alert'>{html.escape(error)}</div>"
    try:
        info = await decks.folders(sub)
    except DeckError as exc:
        return (
            f"<div class='card' id='backups'>{notice}{lead}"
            f"<p class='notice error'>{html.escape(str(exc))}</p></div>"
        )
    found = roots(decks, sub, info)
    current = [r for r in found if r["current"]]
    earlier = [r for r in found if not r["current"]]
    parts = [f"<div class='card' id='backups'>{notice}{lead}"]
    if not current:
        parts.append(
            "<p class='muted'>There is no backup folder on Archidekt yet. The gateway makes it at your top "
            "level the first time it keeps a copy.</p>"
        )
    for r in current:
        parts.append(_folder_block(r, csrf_in, earlier=False))
    if earlier:
        parts.append(
            "<h3 class='ui-section'>Renamed backup folders</h3><p class='muted small'>The gateway put "
            "backup copies in these before they were renamed. It still knows them as its backups, so it "
            "never deletes them as ordinary folders; delete them on Archidekt when you no longer need "
            "the copies.</p>"
        )
        parts += [_folder_block(r, csrf_in, earlier=True) for r in earlier]
    parts.append("</div>")
    return "".join(parts)


def _folder_block(r: dict[str, Any], csrf_in: str, *, earlier: bool) -> str:
    fid = int(r["id"])
    name = html.escape(r["name"])
    head = f"<p><strong>“{name}”</strong> is {_where(r)}.</p>"
    move = ""
    if not r["top"]:
        why = (
            ""
            if earlier
            else "<p class='small'>New backup copies go to a backup folder at your top level, and a folder "
            "with this one inside can't be moved or deleted from the gateway. Moving it to your top level "
            "puts it right.</p>"
        )
        move = (
            f"{why}<form method='post' class='inbox'>{csrf_in}"
            "<input type='hidden' name='action' value='backup_top'>"
            f"<input type='hidden' name='folder_id' value='{fid}'>"
            "<div class='ui-actions form-save'>"
            "<button class='primary'>Move to your top level</button></div></form>"
        )
    rename_note = (
        ""
        if earlier
        else "<p class='small muted'>After a rename the folder shows in My decks like any other, the copies "
        "already made stay in it, and the next backup copy goes into a new “"
        + html.escape(r["name"])
        + "” folder at your top level.</p>"
    )
    rename = (
        f"<form method='post' class='inbox'>{csrf_in}"
        "<input type='hidden' name='action' value='backup_rename'>"
        f"<input type='hidden' name='folder_id' value='{fid}'>"
        f"<label for='bk-name-{fid}'>New name</label>"
        f"<input id='bk-name-{fid}' type='text' name='name' maxlength='100' required "
        f"value='{name}' autocomplete='off'>"
        f"{rename_note}"
        "<div class='ui-actions form-save'><button class='btn'>Rename</button></div></form>"
    )
    return f"<div class='bkf'>{head}{move}{rename}</div>"
