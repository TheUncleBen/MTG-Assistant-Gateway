from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from typing import TYPE_CHECKING, Any

from .archidekt import plain_text
from .decklist import clean_text
from .digits import is_digits

if TYPE_CHECKING:
    from .decks import DeckService

BIO_MAX = 1000
USERNAME_RE = re.compile(r"[\w.@+-]{1,150}")
EMAIL_SWITCHES = {
    "contactable": ("profile", "contactable", "Other members may email you"),
    "newsletter": ("profile", "newsletterable", "Archidekt's newsletter"),
    "comment_emails": ("profile", "comment_notification_emailable", "Emails about comments on your decks"),
    "site_notifications": ("accountSettings", "noArchidektNotifications", "Archidekt's alerts"),
}
DECK_VIEWS = {"card": 0, "text": 1, "grid": 2, "scroll": 3, "table": 4, "brewer": 5}
GAMES = {"paper": 1, "mtgo": 2, "arena": 3}
GROUP_BY_LABELS = (
    ("Categories", 0), ("Categories (multiple)", 6), ("Type", 1), ("Mana value", 2),
    ("Mana value (spells)", 18), ("Full deck", 3), ("Color tag", 4), ("EDH bracket", 20),
    ("Collection", 5), ("Foiling", 22), ("Rarity", 7), ("Salt", 8), ("Price", 9), ("Color", 10),
    ("Color (Spells)", 21), ("Identity", 11), ("Date added", 12), ("Edition name", 13),
    ("Print date (range)", 26), ("Artist name", 14), ("Power", 15), ("Toughness", 16),
    ("Category quantity", 17), ("Canlander pts", 19),
)  # fmt: skip
SORT_LABELS = (
    ("Alphabet", 0), ("Mana value", 1), ("Type", 9), ("Price", 2), ("Edition", 3), ("Edition date", 16),
    ("Color", 4), ("Identity", 14), ("Color tag", 5), ("Collection", 6), ("Salt", 7), ("EDHREC Rank", 15),
    ("Date added", 8), ("Power", 10), ("Toughness", 11), ("Rarity", 17), ("Category quantity", 12),
    ("Card finish", 13), ("Artist name", 18), ("Mana value (default)", 19),
)  # fmt: skip
PRICE_SOURCE_LABELS = (
    ("Card Kingdom ($)", 1), ("TCGplayer ($)", 2), ("Mana Pool ($)", 6), ("Star City Games ($)", 5),
    ("Cardsphere ($)", 10), ("Cardhoarder (tix)", 3), ("Cardmarket (€)", 4), ("Card Trader (€)", 8),
    ("TCG Land (MXN)", 7), ("None", 99),
)  # fmt: skip


def choice_key(label: str) -> str:
    words = label.lower()
    for money in (" ($)", " (tix)", " (€)", " (mxn)"):
        words = words.removesuffix(money)
    return words


GROUP_BY = {choice_key(w): v for w, v in GROUP_BY_LABELS}
SORT_BY = {choice_key(w): v for w, v in SORT_LABELS}
PRICE_SOURCES = {choice_key(w): v for w, v in PRICE_SOURCE_LABELS}
PRICE_SLOTS = {"price_source_1": 0, "price_source_2": 1}
PREFERENCES = {
    "deck_view": ("deckView", "Deck view", DECK_VIEWS),
    "group_by": ("deckStack", "Group by", GROUP_BY),
    "sort_by": ("deckSorting", "Sort by", SORT_BY),
    "price_source_1": ("deckPrices", "First price source", PRICE_SOURCES),
    "price_source_2": ("deckPrices", "Second price source", PRICE_SOURCES),
    "search_game": ("searchGame", "Card search shows", GAMES),
    "unique_search": ("searchUnique", "Card search shows one printing per card", {"on": 1, "off": 0}),
    "use_default_categories": (
        "noUseDefaultCategories",
        "Use my default categories when adding cards",
        {"on": False, "off": True},
    ),
    "show_custom_uploads": ("show_custom_uploads", "Show custom card uploads", {"on": True, "off": False}),
}
FIELDS = ("bio", "username", "email", "preference", "collection_public")


def _err(text: str) -> Exception:
    from .decks import DeckError

    return DeckError("invalid", text)


def _bio_text(value: Any) -> str:
    text = plain_text(str(value or ""))
    text = "".join(
        ch for ch in text if ch == "\n" or unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp")
    )
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def bio_doc(text: str) -> str:
    return json.dumps({"ops": [{"insert": (text + "\n") if text else "\n"}]})


def bio_words(doc: Any) -> str:
    try:
        ops = json.loads(doc).get("ops") if isinstance(doc, str) else None
    except (ValueError, AttributeError):
        return ""
    return "".join(
        str(o.get("insert")) for o in ops or [] if isinstance(o, dict) and isinstance(o.get("insert"), str)
    ).strip()


def _onoff(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise _err(f"{what} takes true or false.")
    return value


def plan(field: Any, params: dict[str, Any], now: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    prof = now.get("profile") or {}
    sett = now.get("accountSettings") or {}
    if field == "bio":
        text = _bio_text(params.get("bio"))
        if len(text) > BIO_MAX:
            raise _err(f"A bio is at most {BIO_MAX} characters here.")
        before = bio_words(prof.get("bio"))
        return {"profile": {"bio": bio_doc(text)}}, {
            "text": "Change your public Archidekt bio" if text else "Clear your public Archidekt bio",
            "before_text": before or "(empty)",
            "after_text": text or "(empty)",
            "same": before == text,
        }
    if field == "username":
        name = clean_text(str(params.get("username") or ""))
        if not USERNAME_RE.fullmatch(name):
            raise _err("A username is 1 to 150 letters, digits and . @ + - _ (Archidekt may refuse some).")
        return {"username": name}, {
            "text": f"Change your Archidekt username from {now.get('username')} to {name}",
            "note": "Your profile and deck addresses on Archidekt use your username, so old links to "
            "your profile stop working. The gateway keeps your link.",
            "same": name == now.get("username"),
        }
    if field == "email":
        switch = params.get("switch")
        if switch not in EMAIL_SWITCHES:
            raise _err(f"switch must be one of: {', '.join(EMAIL_SWITCHES)}.")
        group, key, label = EMAIL_SWITCHES[switch]
        on = _onoff(params.get("on"), "on")
        value = (not on) if key == "noArchidektNotifications" else on
        was = (sett if group == "accountSettings" else prof).get(key)
        return {group: {key: value}}, {"text": f"{label}: {'on' if on else 'off'}", "same": was == value}
    if field == "preference":
        pref = params.get("preference")
        if pref not in PREFERENCES:
            raise _err(f"preference must be one of: {', '.join(PREFERENCES)}.")
        key, label, choices = PREFERENCES[pref]
        pick = str(params.get("value") or "").strip().lower()
        if pick not in choices:
            raise _err(f"{pref} takes one of: {', '.join(choices)}.")
        value = choices[pick]
        if pref in PRICE_SLOTS:
            now_list = sett.get(key)
            if not isinstance(now_list, list) or len(now_list) != len(PRICE_SLOTS):
                raise _err(
                    "Archidekt has no price sources for your account yet. Choose them once on Archidekt."
                )
            was_value = now_list[PRICE_SLOTS[pref]]
            sources = list(now_list)
            sources[PRICE_SLOTS[pref]] = value
            return {"accountSettings": {key: sources}}, {
                "text": f"{label}: {pick} (Archidekt's New Device Default Settings)",
                "same": was_value == value,
            }
        return {"accountSettings": {key: value}}, {
            "text": f"{label}: {pick} (Archidekt's New Device Default Settings)",
            "same": sett.get(key) == value,
        }
    if field == "collection_public":
        on = _onoff(params.get("on"), "on")
        return {"profile": {"is_collection_public": on}}, {
            "text": "Make your binder public on Archidekt: anyone can see it"
            if on
            else "Make your binder private on Archidekt",
            "same": prof.get("is_collection_public") == on,
        }
    raise _err(f"field must be one of: {', '.join(FIELDS)}.")


def landed(body: dict[str, Any], now: dict[str, Any]) -> bool:
    if "username" in body and now.get("username") != body["username"]:
        return False
    for group in ("profile", "accountSettings"):
        for k, v in (body.get(group) or {}).items():
            got = (now.get(group) or {}).get(k)
            if k == "bio":
                if bio_words(got) != bio_words(v):
                    return False
            elif got != v:
                return False
    return True


def user_id(decks: DeckService, sub: str) -> int:
    _token, link = decks._token(sub)
    uid = str(link.get("archidekt_user_id") or "")
    if not is_digits(uid):
        from .decks import DeckError

        raise DeckError(
            "unavailable",
            "The gateway doesn't know your Archidekt account's number yet. Link Archidekt again on "
            "the Account page, then try again.",
        )
    return int(uid)


async def read(decks: DeckService, sub: str) -> dict[str, Any]:
    uid = user_id(decks, sub)
    return await decks._call(sub, lambda token, *_: decks.client.user_private(token, uid))


async def send(decks: DeckService, sub: str, body: dict[str, Any]) -> dict[str, Any]:
    from .decks import settled

    decks._writes_switch()
    uid = user_id(decks, sub)
    client = decks.client
    await decks._call_unslotted(
        sub,
        lambda token, *_: client.patch_user_private(
            token,
            uid,
            profile=body.get("profile"),
            settings=body.get("accountSettings"),
            username=body.get("username"),
        ),
    )
    back = await settled(
        lambda: decks._call_unslotted(sub, lambda token, *_: client.user_private(token, uid)),
        lambda now: not landed(body, now),
    )
    ok = landed(body, back)
    if ok and "username" in body:
        decks.db.set_link_username(sub, str(body["username"]))
    return {"verified": ok}


async def notifications(decks: DeckService, sub: str) -> dict[str, Any]:
    uid = user_id(decks, sub)
    rows = await decks._call(sub, lambda token, *_: decks.client.notifications(token, uid))
    out = notification_rows(rows)
    return {"notifications": out, "unseen": sum(1 for n in out if not n["seen"])}


def notification_rows(rows: list[Any]) -> list[dict[str, Any]]:
    out = []
    for n in rows[:100]:
        if not isinstance(n, dict):
            continue
        out.append(
            {
                "kind": str(n.get("notificationType") or ""),
                "text": clean_text(str(n.get("text") or ""))[:500],
                "seen": bool(n.get("seen")),
                "url": notification_url(n),
            }
        )
    return out


def notification_url(n: dict[str, Any]) -> str | None:
    kind = str(n.get("notificationType") or "")
    link = n.get("linkId")
    own = n.get("selfId") if n.get("selfId") is not None else link
    if kind in ("ForumThread", "Global", "Sticky", "Features") and is_digits(str(own)):
        return f"https://archidekt.com/forum/thread/{own}"
    if kind in ("Deck", "DeckThread", "DeckUserEditorLink") and is_digits(str(link)):
        return f"https://archidekt.com/decks/{link}"
    if kind == "News" and is_digits(str(link)):
        return f"https://archidekt.com/news/{link}"
    if kind == "Profile" and isinstance(link, str | int) and str(link).strip():
        return f"https://archidekt.com/user/{link}"
    if kind == "Contest" and is_digits(str(link)):
        return f"https://archidekt.com/contest/discussion/{link}"
    return None


def summary(now: dict[str, Any]) -> dict[str, Any]:
    prof = now.get("profile") or {}
    sett = now.get("accountSettings") or {}
    email = {}
    for name, (group, key, _label) in EMAIL_SWITCHES.items():
        got = (sett if group == "accountSettings" else prof).get(key)
        if isinstance(got, bool):
            email[name] = (not got) if key == "noArchidektNotifications" else got
    prefs = {}
    for name, (key, _label, choices) in PREFERENCES.items():
        got = sett.get(key)
        if name in PRICE_SLOTS:
            got = got[PRICE_SLOTS[name]] if isinstance(got, list) and len(got) == len(PRICE_SLOTS) else None
        prefs[name] = next((k for k, v in choices.items() if v == got), None)
    return {
        "username": str(now.get("username") or ""),
        "bio": bio_words(prof.get("bio")),
        "collection_public": prof.get("is_collection_public"),
        "email": email,
        "preferences": prefs,
    }


AVATAR_MAX_BYTES = 1_000_000
AVATAR_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png"}
PICTURE_TYPES = ("JPEG", "PNG", "WEBP")
AVATAR_SIDE = 1024


def clean_avatar(raw: bytes) -> tuple[bytes, str]:
    from .account_lists import DECODE_LOCK

    with DECODE_LOCK:
        return _clean_avatar(raw)


async def clean_avatar_async(raw: bytes) -> tuple[bytes, str]:
    from .account_lists import decode_turn

    async with decode_turn():
        return await asyncio.to_thread(clean_avatar, raw)


NOT_A_PICTURE = "That file is not a picture the gateway can read. Use JPEG or PNG."


def _clean_avatar(raw: bytes) -> tuple[bytes, str]:
    import io

    from PIL import Image, UnidentifiedImageError

    from .account_lists import PICTURE_MAX_PIXELS, jpeg_scale

    if not raw:
        raise _err("Choose a picture first.")
    if len(raw) > AVATAR_MAX_BYTES:
        raise _err("The picture is larger than 1 MB, Archidekt's limit. Choose a smaller one.")
    try:
        with Image.open(io.BytesIO(raw), formats=PICTURE_TYPES) as probe:
            fmt = probe.format
            w, h = probe.size
    except Image.DecompressionBombError as exc:
        raise _err("The picture has too many pixels. Choose a smaller one.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise _err(NOT_A_PICTURE) from exc
    if fmt not in AVATAR_FORMATS:
        raise _err("Use a JPEG or PNG picture.")
    try:
        with Image.open(io.BytesIO(raw), formats=PICTURE_TYPES) as img:
            ratio = min(1.0, AVATAR_SIDE / max(w, h))
            jpeg_scale(img, (round(w * ratio), round(h * ratio)))
            if img.size[0] * img.size[1] > PICTURE_MAX_PIXELS:
                raise _err("The picture has too many pixels. Choose a smaller one.")
            img.load()
            if img.mode not in ("1", "P"):
                img.thumbnail((AVATAR_SIDE, AVATAR_SIDE), Image.LANCZOS)
            pic = img.convert("RGB") if fmt == "JPEG" else img.convert("RGBA")
        pic.thumbnail((AVATAR_SIDE, AVATAR_SIDE), Image.LANCZOS)
    except Image.DecompressionBombError as exc:
        raise _err("The picture has too many pixels. Choose a smaller one.") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise _err(NOT_A_PICTURE) from exc
    clean = Image.new(pic.mode, pic.size)
    clean.paste(pic)
    out = io.BytesIO()
    if fmt == "JPEG":
        clean.save(out, format="JPEG", quality=92)
    else:
        clean.save(out, format="PNG", optimize=True)
    data = out.getvalue()
    if len(data) > AVATAR_MAX_BYTES:
        raise _err("The picture is larger than 1 MB once saved again. Choose a smaller one.")
    return data, "avatar.jpg" if fmt == "JPEG" else "avatar.png"


async def set_avatar(decks: DeckService, sub: str, raw: bytes) -> dict[str, Any]:
    from .decks import settled

    data, name = await clean_avatar_async(raw)
    decks._writes_switch()
    uid = user_id(decks, sub)
    client = decks.client
    url = await decks._call(sub, lambda token, *_: client.upload_avatar(token, uid, data, name))
    decks._audit("profile_picture_uploaded", sub=sub)

    async def shown() -> Any:
        return ((await read(decks, sub)).get("profile") or {}).get("avatar")

    got = await settled(shown, lambda now: isinstance(url, str) and now != url)
    return {"avatar": got, "verified": isinstance(url, str) and got == url}
