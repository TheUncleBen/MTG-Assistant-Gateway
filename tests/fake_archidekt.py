from __future__ import annotations

import asyncio
import base64
import datetime
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

from mtg_gateway.archidekt_csv import parse_export, to_deck_json

from .fake_archidekt_account import AccountFake


def _now_iso(ago: float = 0.0) -> str:
    then = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=ago)
    return then.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


FIXTURE = Path(__file__).parent / "fixtures" / "sample_deck.csv"

CARD_DB = {
    "arcane signet": {"id": 9001, "oracleCard": {"name": "Arcane Signet"}},
    "rampant growth": {"id": 9002, "oracleCard": {"name": "Rampant Growth"}},
    "sol ring": {"id": 9003, "oracleCard": {"name": "Sol Ring"}},
    "forest": {"id": 9004, "oracleCard": {"name": "Forest"}},
    "island": {"id": 9005, "oracleCard": {"name": "Island"}},
    "aesi, tyrant of gyre strait": {"id": 9006, "oracleCard": {"name": "Aesi, Tyrant of Gyre Strait"}},
    "opt": {"id": 9007, "oracleCard": {"name": "Opt"}},
    "swamp": {"id": 9008, "oracleCard": {"name": "Swamp"}},
    "delver of secrets // insectile aberration": {
        "id": 9009,
        "uid": "11bf83bb-c95b-4b4f-9a56-ce7a1816307a",
        "oracleCard": {"name": "Delver of Secrets // Insectile Aberration", "layout": "transform"},
    },
    "acidic slime": {"id": 9010, "oracleCard": {"name": "Acidic Slime"}},
}


PRINTINGS = [
    {
        "id": 87176,
        "uid": "be68e315-ffef-40a8-8a46-1c042b148c03",
        "oracleCard": {"name": "Swamp"},
        "edition": {"editioncode": "m21"},
        "collectorNumber": "267",
        "options": ["Normal", "Foil"],
    },
    {
        "id": 91043,
        "uid": "58b26011-e103-45c4-a253-900f4e6b2eeb",
        "oracleCard": {"name": "Sol Ring"},
        "edition": {"editioncode": "cmr"},
        "collectorNumber": "472",
        "options": ["Normal"],
    },
    {
        "id": 124026,
        "uid": "00000000-0000-4000-8000-000000124026",
        "oracleCard": {"name": "Sol Ring"},
        "edition": {"editioncode": "sld"},
        "collectorNumber": "1074",
        "options": ["Etched"],
    },
    {
        "id": 124027,
        "uid": "00000000-0000-4000-8000-000000124027",
        "oracleCard": {"name": "Sol Ring"},
        "edition": {"editioncode": "sld"},
        "collectorNumber": "1075",
        "options": ["Normal", "Foil", "Etched"],
    },
]


def log_row(
    action: str,
    card: dict[str, Any] | str,
    data: dict[str, Any],
    *,
    who: str = "alice",
    at: str = "2026-10-21T08:00:00.000000Z",
    deck_id: int = 42,
    custom: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(card, str):
        card = {"id": 91043, "oracleCard": {"name": card}}
    return {
        "id": 900000 + sum(map(ord, at + action)),
        "deckId": deck_id,
        "updatedBy": {"id": 77, "username": who, "avatar": None},
        "card": None if custom else json.loads(json.dumps(card)),
        "customCard": custom,
        "createdAt": at,
        "updatedAt": at,
        "action": action,
        "data": data,
    }


class FakeArchidekt:
    def __init__(self) -> None:
        cards = parse_export(FIXTURE.read_text(encoding="utf-8"))
        self.users = {
            "alice": {"password": "pw-alice", "id": 77, "decks": [42]},
            "amy": {"password": "pw-amy", "id": 78, "decks": [43]},
        }
        self.tokens: dict[str, str] = {}
        self.access_ttl = 3600
        self.issue_refresh = True
        self.refresh_calls = 0
        self.account = AccountFake(self)
        self.decks: dict[int, dict[str, Any]] = {
            42: to_deck_json(
                cards,
                deck_id=42,
                name="Sample Commander Deck",
                owner="alice",
                updated_at="2026-10-01T10:00:00Z",
            ),
            43: to_deck_json(
                cards[:5], deck_id=43, name="Amy's deck", owner="amy", updated_at="2026-10-01T10:00:00Z"
            ),
        }
        self.calls: list[tuple[str, str]] = []
        self.uid_lookups: list[list[str]] = []
        self.collection_posts: list[dict[str, Any]] = []
        self.collection_queries: list[dict[str, str]] = []
        self.inject: list[tuple[int | Exception, str | None]] = []
        self.patches: list[dict[str, Any]] = []
        self.fail_patch_silently = False
        self.fail_card_writes = False
        self.garble_card_writes = 0
        self.hold_card_writes: Any = None
        self.timeout_card_writes = False
        self.hold_folder_deletes: Any = None
        self.hold_whole_binder_reads: Any = None
        self.add_rows_lose_finish = False
        self.empty_label_ignored = False
        self.add_rows_swap_printing: dict[int, int] = {}
        self.add_rows_lose_label = False
        self.newer_printings: dict[str, list[dict[str, Any]]] = {}
        self.create_returns_full_deck = True
        self.create_honours_folder = False
        self.last_create_body: dict[str, Any] = {}
        self.fail_deck_reads = False
        self.fail_collection_reads = False
        self.custom_adds_dropped = False
        self.next_rel_id = 2000
        self.next_deck_id = 100
        self.private = {43}
        self.deck_logs: dict[int, list[dict[str, Any]]] = {}
        self.deck_logs_answer: Any = None
        self.relation_deletes: list[int] = []
        self.next_folder_id = 500
        self.folders: dict[str, list[dict[str, Any]]] = {}
        self.deck_folder: dict[int, int] = {}
        self.packages: dict[int, list[dict[str, Any]]] = {}
        self.folder_page_size = 60
        self.folder_deletes: list[dict[str, Any]] = []
        self.folder_details_fail: set[int] = set()
        self.fail_deck_update = False
        self.updates: list[dict[str, Any]] = []
        self.fail_backup: bool | int = False
        self.timed: set[int] = set()
        self.ignore_owner_username = False
        self.username_listing_hides_private = False
        self.list_auth_schemes: list[str] = []
        self.search_params: list[dict[str, str]] = []
        self.search_page_size = 0
        self.search_limit = 1000
        self.collections: dict[str, dict[int, dict[str, Any]]] = {}
        self.next_coll_id = 5000
        self.collection_tag_lists: dict[str, dict[int, dict[str, Any]]] = {}
        self.next_collection_tag_id = 300
        self.new_entry_tags_dropped = False
        self.collection_clears = 0
        self.fail_collection_clear = False
        self.collection_tag_writes: list[tuple[str, str, dict[str, Any] | None]] = []
        self.follows: dict[str, set[int]] = {}
        self.bookmarks: dict[str, set[int]] = {}
        self.editors: dict[int, list[dict[str, Any]]] = {}
        self.next_editor_id = 900
        self.votes: dict[tuple[str, int], int] = {}
        self.vote_calls: list[dict[str, Any]] = []
        self.comments: dict[int, list[dict[str, Any]]] = {}
        self.comment_page_size = 0
        self.forum_sections = [
            {
                "title": "Archidekt",
                "children": [
                    {"title": "General", "description": "Talk about anything", "posts": 1200},
                    {"title": "Deck Help", "description": "Ask for help with a deck", "posts": 300},
                ],
            }
        ]
        self.forum_threads: dict[int, dict[str, Any]] = {
            700001: {"title": "Welcome to the forum", "section": "General", "type": 2, "owner": "amy"},
            700002: {"title": "Best mana rocks?", "section": "General", "type": 0, "owner": "amy"},
            700003: {"title": "Old news", "section": "General", "type": 0, "owner": "amy", "locked": True},
        }
        self.forum_page_changed = False
        self.forum_page_size = 0
        self.site_pages: list[tuple[str, dict[str, str]]] = []
        self.next_comment_id = 800000
        self.tags: dict[int, str] = {1: "budget", 2: "tribal", 3: "Spicy"}
        self.tag_creates = 0
        self.deck_tags: dict[int, list[dict[str, Any]]] = {}
        self.next_tag_rel_id = 90000
        self.deleted: list[int] = []
        self.mass_updates: list[dict[str, Any]] = []
        self.next_category_id = 70000
        self.category_patches: list[dict[str, Any]] = []
        self.category_rename_leaves_cards = False
        self.category_flags_ignored = False
        self.category_creates: list[dict[str, Any]] = []
        self.category_deletes: list[int] = []
        self.category_deletes_with_cards: list[int] = []
        self.category_no_record: set[str] = set()
        self.category_create_ignored = False
        self.category_create_duplicates = False
        self.category_delete_ignored = False
        self.transport = httpx.MockTransport(self.handle)

    def _category_write(self, request: httpx.Request, who: str, cid: int) -> httpx.Response:
        if request.method != "PATCH":
            return httpx.Response(405, json={"detail": f'Method "{request.method}" not allowed.'})
        for d in self.decks.values():
            self._category_ids(d)
        deck = next((d for d in self.decks.values() if any(c["id"] == cid for c in d["categories"])), None)
        if deck is None:
            return httpx.Response(404, json={"detail": "Not found."})
        if deck["owner"]["username"] != who:
            return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})
        body = json.loads(request.content)
        self.category_patches.append({"deck_id": deck["id"], **body})
        flags = ("includedInDeck", "includedInPrice", "isPremier")
        if (
            set(body) != {"name", "id", *flags}
            or body["id"] != cid
            or not isinstance(body["name"], str)
            or not body["name"].strip()
            or any(not isinstance(body[k], bool) for k in flags)
        ):
            return httpx.Response(400, json={"detail": "Invalid category."})
        cat = next(c for c in deck["categories"] if c["id"] == cid)
        if any(c is not cat and c["name"] == body["name"] for c in deck["categories"]):
            return httpx.Response(400, json={"name": [f"Deck already has category named {body['name']}"]})
        old = cat["name"]
        if old != body["name"] and not self.category_rename_leaves_cards:
            for row in deck["cards"]:
                if row.get("categories"):
                    row["categories"] = [body["name"] if x == old else x for x in row["categories"]]
        cat["name"] = body["name"]
        if not self.category_flags_ignored:
            for k in flags:
                cat[k] = body[k]
        deck["updatedAt"] = "2026-10-04T00:00:00Z"
        return httpx.Response(200, json=dict(cat))

    def _category_create(self, request: httpx.Request, who: str) -> httpx.Response:
        body = json.loads(request.content)
        self.category_creates.append(dict(body))
        flags = ("includedInDeck", "includedInPrice", "isPremier")
        if (
            set(body) != {"name", "id", "deck", *flags}
            or body["id"] is not None
            or not isinstance(body["name"], str)
            or not body["name"].strip()
            or any(not isinstance(body[k], bool) for k in flags)
        ):
            return httpx.Response(400, json={"detail": "Invalid category."})
        deck = self.decks.get(body["deck"])
        if deck is None:
            return httpx.Response(404, json={"detail": "Not found."})
        if deck["owner"]["username"] != who:
            return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})
        if self.category_create_ignored:
            return httpx.Response(201, json={})
        hit = next((c for c in deck["categories"] if c["name"] == body["name"]), None)
        if hit is not None and body["name"] not in self.category_no_record:
            return httpx.Response(400, json={"name": [f"Deck already has category named {body['name']}"]})
        if hit is None or self.category_create_duplicates:
            hit = {"name": body["name"]}
            deck["categories"].append(hit)
        self.category_no_record.discard(body["name"])
        self.next_category_id += 1
        hit["id"] = self.next_category_id
        for k in flags:
            hit[k] = body[k]
        deck["updatedAt"] = "2026-10-05T00:00:00Z"
        return httpx.Response(201, json=dict(hit))

    def _category_delete(self, who: str, cid: int) -> httpx.Response:
        deck = next(
            (d for d in self.decks.values() if any(c.get("id") == cid for c in d["categories"])), None
        )
        if deck is None:
            return httpx.Response(404, json={"detail": "Not found."})
        if deck["owner"]["username"] != who:
            return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})
        cat = next(c for c in deck["categories"] if c.get("id") == cid)
        if any(cat["name"] in (r.get("categories") or []) for r in deck["cards"]):
            self.category_deletes_with_cards.append(cid)
            return httpx.Response(400, json={"detail": "Category is not empty."})
        self.category_deletes.append(cid)
        if not self.category_delete_ignored:
            deck["categories"] = [c for c in deck["categories"] if c.get("id") != cid]
            deck["updatedAt"] = "2026-10-06T00:00:00Z"
        return httpx.Response(204)

    def add_removed_row(
        self, deck_id: int, name: str, quantity: int = 1, removed_at: str = "2026-10-20T09:30:00Z"
    ) -> int:
        card = next(
            (
                json.loads(json.dumps(c["card"]))
                for d in self.decks.values()
                for c in d["cards"]
                if c["card"]["oracleCard"]["name"] == name
            ),
            None,
        )
        assert card is not None, name
        self.next_rel_id += 1
        self.decks[deck_id]["cards"].append(
            {
                "id": self.next_rel_id,
                "quantity": quantity,
                "modifier": "Normal",
                "categories": ["Ramp"],
                "card": card,
                "deletedAt": removed_at,
            }
        )
        return self.next_rel_id

    def add_side_row(self, deck_id: int, name: str, quantity: int = 1, category: str = "Maybeboard") -> None:
        deck = self.decks[deck_id]
        if not any(c["name"] == category for c in deck["categories"]):
            deck["categories"].append({"name": category, "isPremier": False, "includedInDeck": False})
        card = self.printing(CARD_DB[name.lower()]["id"]) if name.lower() in CARD_DB else None
        if card is None:
            for d in self.decks.values():
                for c in d["cards"]:
                    if c["card"]["oracleCard"]["name"] == name:
                        card = json.loads(json.dumps(c["card"]))
                        break
                if card:
                    break
        assert card is not None, name
        self.next_rel_id += 1
        deck["cards"].append(
            {
                "id": self.next_rel_id,
                "quantity": quantity,
                "modifier": "Normal",
                "categories": [category],
                "card": card,
            }
        )

    def _user_id(self, who: str) -> int:
        return int(self.users[who]["id"])

    def _username(self, user_id: int) -> str | None:
        return next((n for n, u in self.users.items() if u["id"] == user_id), None)

    def owned_count(self, who: str, oracle_name: str) -> int:
        return sum(
            r["quantity"]
            for r in self.collections.get(who, {}).values()
            if r["card"]["oracleCard"]["name"].lower() == oracle_name.lower()
        )

    def _category_ids(self, deck: dict[str, Any]) -> None:
        for c in deck["categories"]:
            if c.get("name") in self.category_no_record:
                c["id"] = None
                continue
            if not isinstance(c.get("id"), int):
                self.next_category_id += 1
                c["id"] = self.next_category_id
            c.setdefault("includedInPrice", c.get("includedInDeck") is not False)

    def _deck_for(self, deck: dict[str, Any], who: str | None) -> dict[str, Any]:
        self._category_ids(deck)
        out = json.loads(json.dumps(deck))
        owner = out["owner"]["username"]
        out["owner"] = {"id": self._user_id(owner), **out["owner"]}
        root = 300000 + out["id"]
        votes = [v for (u, r), v in self.votes.items() if r == root]
        out.setdefault("commentRoot", root)
        out["points"] = sum(1 if v == 1 else -1 for v in votes)
        out["userInput"] = self.votes.get((who or "", root), 0)
        out["bookmarked"] = who is not None and out["id"] in self.bookmarks.get(who, set())
        out["viewCount"] = out.get("viewCount", 0)
        out["deckTags"] = [dict(r) for r in self.deck_tags.get(out["id"], [])]
        if out["id"] in self.account.help:
            out["deckHelp"] = dict(self.account.help[out["id"]])
        out["parentFolder"] = self.deck_folder.get(out["id"], 1000 + self._user_id(owner))
        out.setdefault("featured", "")
        out.setdefault("customFeatured", "")
        for c in out["cards"]:
            c["card"]["owned"] = self.owned_count(who, c["card"]["oracleCard"]["name"]) if who else 0
        return out

    def _collection_row(self, rid: int, card: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return {
            "id": rid,
            "game": body.get("game", 1),
            "quantity": int(body["quantity"]),
            "card": card,
            "modifier": body.get("modifier") or "Normal",
            "language": body.get("language") or 1,
            "condition": body.get("condition") or 1,
            "tags": body.get("tags") or [],
            "purchasePrice": body.get("purchasePrice"),
            "createdAt": now,
            "modifiedAt": now,
        }

    @staticmethod
    def _entry_answer(row: dict[str, Any]) -> dict[str, Any]:
        return {**{k: v for k, v in row.items() if k != "tags"}, "card": row["card"]["id"]}

    @staticmethod
    def _tag_fields_missing(body: dict[str, Any]) -> httpx.Response | None:
        bad = [k for k in ("tagname", "tagcolor") if not str(body.get(k) or "").strip()]
        if not bad:
            return None
        return httpx.Response(400, json={k: ["This field is required."] for k in bad})

    @staticmethod
    def _tag_answer(tag: dict[str, Any]) -> dict[str, Any]:
        return {"id": tag["id"], "tagname": tag["name"], "tagcolor": tag["color"]}

    def _bad_record_tags(self, who: str, body: dict[str, Any]) -> bool:
        if "tags" not in body or body["tags"] is None:
            return False
        tags = body["tags"]
        mine_tags = self.collection_tag_lists.get(who, {})
        return not isinstance(tags, list) or any(
            isinstance(t, bool) or not isinstance(t, int) or t not in mine_tags for t in tags
        )

    @staticmethod
    def _bad_collection_enum(body: dict[str, Any]) -> bool:
        for key, top in (("condition", 5), ("language", 11)):
            value = body.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= top:
                return True
        return False

    def _comment(self, cid: int, who: str) -> dict[str, Any]:
        for comments in self.comments.values():
            for c in comments:
                if c["id"] == cid:
                    return c
        raise KeyError(cid)

    def _folder_name(self, username: str, folder_id: int | None) -> str | None:
        return next((f["name"] for f in self.folders.get(username, []) if f["id"] == folder_id), None)

    async def _after(self, held: Any, request: httpx.Request) -> httpx.Response:
        for _ in range(150):
            if held.is_set():
                break
            await asyncio.sleep(0.1)
        held.set()
        return self.handle(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport)

    def issue_access(self, name: str) -> str:
        now = int(time.time())
        header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
        claims = {"token_type": "access", "exp": now + self.access_ttl, "iat": now, "n": len(self.tokens)}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
        token = f"{header}.{payload}.sig"
        self.tokens[token] = name
        return token

    def expire_access_tokens(self) -> None:
        for token in [t for t in self.tokens if "." in t]:
            del self.tokens[token]

    def _who(self, token: str) -> str | None:
        name = self.tokens.get(token)
        if name is None or "." not in token:
            return None
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return name if claims["exp"] > time.time() else None

    def bump(self, deck_id: int) -> None:
        self.decks[deck_id]["cards"][0]["quantity"] += 1
        self.decks[deck_id]["updatedAt"] = "2026-10-02T00:00:00Z"

    def know_printing(self, card_id: int, name: str, set_code: str, number: str) -> None:
        self._deck_printings()
        self._known_printings[card_id] = {
            "id": card_id,
            "oracleCard": {"name": name},
            "edition": {"editioncode": set_code},
            "collectorNumber": number,
            "options": ["Normal"],
        }

    def _deck_printings(self) -> list[dict[str, Any]]:
        seen: dict[int, dict[str, Any]] = getattr(self, "_known_printings", {})
        for d in self.decks.values():
            for c in d["cards"]:
                card = c["card"]
                if card["id"] in seen or "edition" not in card:
                    continue
                entry = json.loads(json.dumps(card))
                entry.setdefault("options", sorted({"Normal", c.get("modifier") or "Normal"}))
                seen[card["id"]] = entry
        self._known_printings = seen
        return list(seen.values())

    @staticmethod
    def _deck_size(d: dict[str, Any]) -> int:
        outside = {c["name"] for c in d["categories"] if c.get("includedInDeck") is False}
        return sum(c["quantity"] for c in d["cards"] if (c.get("categories") or [""])[0] not in outside)

    def _listing_row(self, d: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": d["id"],
            "name": d["name"],
            "owner": {"id": self.users[d["owner"]["username"]]["id"], **d["owner"]},
            "updatedAt": d["updatedAt"],
            "deckFormat": 3,
            "private": d["id"] in self.private,
            "parentFolderId": self.deck_folder.get(d["id"]),
            "parentFolderName": self._folder_name(d["owner"]["username"], self.deck_folder.get(d["id"])),
            "size": self._deck_size(d),
            "edhBracket": d.get("edhBracket"),
            "colors": d.get("colors") or {"W": 0, "U": 12, "B": 0, "R": 0, "G": 14},
            "featured": d.get("featured") or "",
            "tags": ([{"id": 1, "name": "ramp"}, {"id": 2, "name": "sea monsters"}] if d["id"] == 42 else []),
        }

    def _site_page(self, path: str, params: dict[str, str]) -> httpx.Response:
        self.site_pages.append((path, params))
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if len(parts) == 2 and parts[0] == "u":
            name = next((n for n in self.users if n.casefold() == parts[1].casefold()), None)
            if name is None:
                return httpx.Response(404, text="<html>Not found</html>")
            uid = self._user_id(name)
            others = [{"id": self._user_id(n), "username": n} for n in sorted(self.users) if n != name]
            props = {
                "profile": {
                    "id": uid,
                    "username": name,
                    "profile": {"bio": "", "avatar": None},
                    "deckCount": len([d for d in self.users[name].get("decks", []) if d not in self.private]),
                    "followerCount": sum(1 for f in self.follows.values() if uid in f),
                },
                "followers": others[:3],
            }
        elif parts == ["forum"]:
            props: dict[str, Any] = {"forums": {"results": self.forum_sections}}
        elif len(parts) == 3:
            rows = [
                {
                    "id": tid,
                    "title": t["title"],
                    "type": t["type"],
                    "archived": False,
                    "owner": {"username": t["owner"]},
                    "childrenCount": len([c for c in self.comments.get(tid, []) if c["parent"] == tid]),
                    "points": 3,
                    "recentPost": {"createdAt": _now_iso(ago=7200), "owner": {"username": t["owner"]}},
                }
                for tid, t in self.forum_threads.items()
                if t["section"] == parts[2] and params.get("q", "").lower() in t["title"].lower()
            ]
            count = len(rows)
            if self.forum_page_size:
                page = int(params.get("page", "1"))
                rows = rows[(page - 1) * self.forum_page_size : page * self.forum_page_size]
            threads = {"count": count, "results": rows}
            props = {"category": parts[1], "section": parts[2], "threads": threads}
        else:
            return httpx.Response(404, text="<html>Not found</html>")
        data = (
            ""
            if self.forum_page_changed
            else (
                '<script id="__NEXT_DATA__" type="application/json">'
                + json.dumps({"props": {"pageProps": props}, "page": "/forum"}).replace("<", "\\u003c")
                + "</script>"
            )
        )
        return httpx.Response(200, text=f"<html><body><div id='__next'></div>{data}</body></html>")

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((request.method, path))
        if (path.startswith("/forum") or path.startswith("/u/")) and request.method == "GET":
            return self._site_page(path, dict(request.url.params))
        if request.method != "GET":
            self._deck_printings()
        if self.inject:
            answer, retry_after = self.inject.pop(0)
            if isinstance(answer, Exception):
                raise answer
            headers = {"Retry-After": retry_after} if retry_after else {}
            return httpx.Response(answer, json={"detail": "injected"}, headers=headers)
        if path == "/api/rest-auth/login/":
            body = json.loads(request.content)
            name = body.get("username") or body.get("email", "").split("@")[0]
            user = self.users.get(name)
            if not user or body.get("password") != user["password"]:
                return httpx.Response(
                    400, json={"non_field_errors": ["Unable to log in with provided credentials."]}
                )
            token = self.issue_access(name)
            body = {"access_token": token, "user": {"id": user["id"], "username": name}}
            if self.issue_refresh:
                self.tokens[f"ref-{name}"] = name
                body["refresh_token"] = f"ref-{name}"
            return httpx.Response(200, json=body)
        if path == "/api/rest-auth/token/refresh/":
            self.refresh_calls += 1
            body = json.loads(request.content)
            refresh = body.get("refresh")
            name = self.tokens.get(refresh) if isinstance(refresh, str) and "." not in refresh else None
            if name is None:
                return httpx.Response(
                    401, json={"detail": "Token is invalid or expired", "code": "token_not_valid"}
                )
            token = self.issue_access(name)
            expiry = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + self.access_ttl))
            return httpx.Response(200, json={"access": token, "access_token_expiration": expiry})
        auth = request.headers.get("Authorization", "")
        scheme, _, token = auth.partition(" ")
        who = self._who(token) if scheme == "JWT" else None
        parts = path.strip("/").split("/")
        if (
            who is None
            and request.method == "GET"
            and len(parts) == 3
            and parts[1] == "decks"
            and parts[2].isdigit()
        ):
            deck = self.decks.get(int(parts[2]))
            if deck is None or int(parts[2]) in self.private:
                return httpx.Response(404, json={"detail": "Not found."})
            return httpx.Response(200, json=self._deck_for(deck, None))
        if path == "/api/decks/precons/" and request.method == "GET":
            rows = [self._listing_row(d) for d in self.decks.values() if d["id"] not in self.private]
            return httpx.Response(200, json={"Sample Set (SMP)": rows[:1], "Older Set (OLD)": rows[1:2]})
        if who is None and not (path == "/api/decks/v3/" and request.method == "GET" and not auth):
            if auth:
                return httpx.Response(401, json={"detail": "Given token not valid for any token type"})
            return httpx.Response(401, json={"detail": "Authentication credentials were not provided."})
        if who is not None:
            answered = self.account.handle(request, who, path)
            if answered is not None:
                return answered
        if path == "/api/decks/folderTree/" and request.method == "GET":
            root = 1000 + self.users[who]["id"]
            mine = self.folders.get(who, [])

            def kids(parent: int) -> list[dict[str, Any]] | None:
                got = [
                    {**{k: v for k, v in f.items() if k != "parent"}, "children": kids(f["id"])}
                    for f in mine
                    if f.get("parent", root) == parent
                ]
                return got or None

            tree = {"id": root, "name": "root", "children": kids(root), "private": False}
            return httpx.Response(200, json=tree)
        if path == "/api/decks/folders/" and request.method == "POST":
            body = json.loads(request.content)
            assert body["parentFolder"] == 1000 + self.users[who]["id"], body
            self.next_folder_id += 1
            folder = {"id": self.next_folder_id, "name": body["name"], "private": body["private"]}
            self.folders.setdefault(who, []).append(folder)
            return httpx.Response(201, json={**folder, "parentFolder": body["parentFolder"]})
        if path == "/api/massUpdate/" and request.method == "PATCH":
            body = json.loads(request.content)
            self.mass_updates.append(body)
            own = {f["id"] for f in self.folders.get(who, [])} | {1000 + self.users[who]["id"]}
            for item in body.get("items", []):
                patch = item.get("patch") or {}
                if item.get("type") == "deck":
                    deck = self.decks.get(item.get("id"))
                    if deck is None or deck["owner"]["username"] != who:
                        return httpx.Response(404, json={"detail": "Not found."})
                    if "parentFolder" in patch:
                        if patch["parentFolder"] not in own:
                            return httpx.Response(400, json={"parentFolder": ["Invalid folder."]})
                        self.deck_folder[deck["id"]] = patch["parentFolder"]
                elif item.get("type") == "folder":
                    folder = next((f for f in self.folders.get(who, []) if f["id"] == item.get("id")), None)
                    if folder is None:
                        return httpx.Response(404, json={"detail": "Not found."})
                    if "name" in patch:
                        folder["name"] = patch["name"]
                    if "parentFolder" in patch:
                        if patch["parentFolder"] not in own or patch["parentFolder"] == folder["id"]:
                            return httpx.Response(400, json={"parentFolder": ["Invalid folder."]})
                        folder["parent"] = patch["parentFolder"]
                else:
                    return httpx.Response(400, json={"items": ["Unknown type."]})
            return httpx.Response(200, json={"ok": True})
        if (
            len(parts) == 4
            and parts[1:3] == ["decks", "folders"]
            and parts[3].isdigit()
            and request.method == "GET"
        ):
            fid = int(parts[3])
            mine = self.folders.get(who, [])
            root = 1000 + self.users[who]["id"]
            if fid != root and not any(f["id"] == fid for f in mine):
                return httpx.Response(404, json={"detail": "Not found."})
            if fid in self.folder_details_fail:
                return httpx.Response(500, json={"detail": "Server error."})
            rows = [
                {"id": d["id"], "name": d["name"], "cardPackage": False}
                for d in self.decks.values()
                if d["owner"]["username"] == who and self.deck_folder.get(d["id"], root) == fid
            ] + [{**p, "cardPackage": True} for p in self.packages.get(fid, [])]
            page = int(request.url.params.get("page") or 1)
            size = self.folder_page_size
            chunk = rows[(page - 1) * size : page * size]
            subs = [{"id": f["id"], "name": f["name"]} for f in mine if f.get("parent", root) == fid]
            more = page * size < len(rows)
            return httpx.Response(
                200,
                json={
                    "id": fid,
                    "subfolders": subs,
                    "decks": chunk,
                    "count": len(rows),
                    "next": "more" if more else None,
                },
            )
        if path == "/api/decks/folders/deleteItems/" and request.method == "POST":
            held = self.hold_folder_deletes
            if held is not None and not held.is_set():
                return self._after(held, request)
            body = json.loads(request.content)
            self.folder_deletes.append(body)
            mine = self.folders.get(who, [])
            root = 1000 + self.users[who]["id"]
            for item in body.get("items", []):
                if item.get("type") != "folder" or not any(f["id"] == item.get("id") for f in mine):
                    return httpx.Response(400, json={"items": ["Invalid."]})
                gone = {item["id"]}
                grew = True
                while grew:
                    grew = False
                    for f in mine:
                        if f.get("parent", root) in gone and f["id"] not in gone:
                            gone.add(f["id"])
                            grew = True
                for did in [d for d, f in self.deck_folder.items() if f in gone]:
                    self.decks.pop(did, None)
                    self.deck_folder.pop(did, None)
                for fid in gone:
                    self.packages.pop(fid, None)
                self.folders[who] = [f for f in mine if f["id"] not in gone]
            return httpx.Response(200, json={"ok": True})
        if path == "/api/decks/tags/v2/" and request.method == "GET":
            q = (request.url.params.get("q") or "").lower()
            hits = [{"id": i, "name": n} for i, n in self.tags.items() if q in n.lower()]
            return httpx.Response(200, json={"count": len(hits), "results": hits})
        if path == "/api/decks/tags/" and request.method == "POST":
            self.tag_creates += 1
            return httpx.Response(403, json={"detail": "You do not have permission to perform this action."})
        if path == "/api/decks/tagRelations/" and request.method == "POST":
            body = json.loads(request.content)
            deck = self.decks.get(body.get("deck"))
            if deck is None or deck["owner"]["username"] != who or body.get("tag") not in self.tags:
                return httpx.Response(400, json={"deck": ["Invalid."]})
            self.next_tag_rel_id += 1
            rel = {
                "id": self.next_tag_rel_id,
                "tag": body["tag"],
                "deck": deck["id"],
                "name": self.tags[body["tag"]],
                "position": body.get("position"),
            }
            self.deck_tags.setdefault(deck["id"], []).append(rel)
            return httpx.Response(201, json=rel)
        if (
            len(parts) == 4
            and parts[1:3] == ["decks", "tagRelations"]
            and parts[3].isdigit()
            and request.method == "DELETE"
        ):
            rid = int(parts[3])
            for did, rels in self.deck_tags.items():
                hit = next((r for r in rels if r["id"] == rid), None)
                if hit is not None:
                    if self.decks[did]["owner"]["username"] != who:
                        return httpx.Response(403, json={"detail": "Not yours."})
                    rels.remove(hit)
                    return httpx.Response(204)
            return httpx.Response(404, json={"detail": "Not found."})
        if (
            len(parts) == 3
            and parts[1] == "comments"
            and parts[2].isdigit()
            and request.method in ("PATCH", "DELETE")
        ):
            cid = int(parts[2])
            for flat in self.comments.values():
                hit = next((c for c in flat if c["id"] == cid), None)
                if hit is None:
                    continue
                if hit["owner"]["username"] != who:
                    return httpx.Response(403, json={"detail": "You do not have permission."})
                if request.method == "DELETE":
                    flat[:] = [c for c in flat if c["id"] != cid and c["parent"] != cid]
                    return httpx.Response(204)
                body = json.loads(request.content)
                if isinstance(body.get("text"), str) and body["text"].strip():
                    hit["text"] = body["text"]
                    hit["editedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                return httpx.Response(200, json=hit)
            return httpx.Response(404, json={"detail": "Not found."})
        if len(parts) == 4 and parts[1:3] == ["decks", "category"] and parts[3].isdigit():
            if request.method == "DELETE":
                for d in self.decks.values():
                    self._category_ids(d)
                return self._category_delete(who, int(parts[3]))
            return self._category_write(request, who, int(parts[3]))
        if path == "/api/decks/createCategory/" and request.method == "POST":
            for d in self.decks.values():
                self._category_ids(d)
            return self._category_create(request, who)
        if path == "/api/users/category/" or path.startswith("/api/users/category/"):
            raise AssertionError(f"the gateway called the category templates route {path}")
        if path == "/api/decks/copy/" and request.method == "POST":
            if self.fail_backup is True:
                return httpx.Response(503, json={"detail": "Service unavailable."})
            if self.fail_backup:
                return httpx.Response(self.fail_backup, json={"detail": "Invalid token."})
            body = json.loads(request.content)
            src = self.decks.get(body["copyId"])
            if src is None or (body["copyId"] in self.private and src["owner"]["username"] != who):
                return httpx.Response(404, json={"detail": "Not found."})
            own = {f["id"] for f in self.folders.get(who, [])} | {1000 + self.users[who]["id"]}
            if body["parent_folder"] not in own:
                return httpx.Response(400, json={"parent_folder": ["Invalid folder."]})
            self.next_deck_id += 1
            copy = json.loads(json.dumps(src))
            copy.update(
                id=self.next_deck_id,
                name=body["name"],
                owner={"username": who},
                description="",
                edhBracket=None,
                private=body["private"],
                createdAt=_now_iso(),
                customCards=[],
            )
            for card in copy["cards"]:
                card.update(customCmc=None, flippedDefault=None)
                if src["owner"]["username"] != who and str(card.get("label") or "").startswith(","):
                    card["label"] = ""
            copy["updatedAt"] = copy["createdAt"]
            for cat in copy["categories"]:
                cat.pop("id", None)
            self._category_ids(copy)
            self.timed.add(self.next_deck_id)
            self.decks[self.next_deck_id] = copy
            self.private.add(self.next_deck_id)
            self.deck_folder[self.next_deck_id] = body["parent_folder"]
            return httpx.Response(
                201, json={"name": copy["name"], "id": copy["id"], "parent_folder": body["parent_folder"]}
            )
        if path == "/api/decks/v2/" and request.method == "POST":
            body = json.loads(request.content)
            self.last_create_body = body
            self.next_deck_id += 1
            deck = {
                "id": self.next_deck_id,
                "name": body["name"],
                "owner": {"username": who},
                "updatedAt": "2026-10-03T00:00:00Z",
                "deckFormat": body.get("deckFormat"),
                "private": body.get("private", True),
                "theorycrafted": body.get("theorycrafted") is True,
                "game": body.get("game"),
                "categories": [],
                "cards": [],
            }
            self.decks[self.next_deck_id] = deck
            if self.create_honours_folder and body.get("parentFolder") is not None:
                self.deck_folder[deck["id"]] = int(body["parentFolder"])
            if deck["private"]:
                self.private.add(self.next_deck_id)
            if not self.create_returns_full_deck:
                return httpx.Response(201, json={"id": deck["id"], "name": deck["name"]})
            return httpx.Response(201, json=deck)
        if path == "/api/decks/v3/":
            self.list_auth_schemes.append(scheme)
            wanted = request.url.params.get("ownerUsername")
            wanted_id = request.url.params.get("ownerId")
            if wanted is not None and not self.ignore_owner_username:
                chosen = [d for d in self.decks.values() if d["owner"]["username"] == wanted]
                if self.username_listing_hides_private:
                    chosen = [d for d in chosen if d["id"] not in self.private]
            elif wanted_id is not None:
                chosen = [
                    d
                    for d in self.decks.values()
                    if str(self.users[d["owner"]["username"]]["id"]) == wanted_id
                ]
            else:
                chosen = list(self.decks.values())
            chosen = [d for d in chosen if d["id"] not in self.private or d["owner"]["username"] == who]
            name = request.url.params.get("name")
            if name:
                chosen = [d for d in chosen if name.lower() in d["name"].lower()]
            fmt = request.url.params.get("deckFormat")
            if fmt is not None:
                chosen = [d for d in chosen if str(3) == fmt]
            bracket = request.url.params.get("edhBracket")
            if bracket is not None:
                chosen = [d for d in chosen if str(d.get("edhBracket")) == bracket]
            commander = request.url.params.get("commanderName")
            if commander is not None:
                chosen = [
                    d
                    for d in chosen
                    if any(
                        "Commander" in (c.get("categories") or [])
                        and c["card"]["oracleCard"]["name"].lower() == commander.lower()
                        for c in d["cards"]
                    )
                ]
                if not chosen:
                    self.search_params.append(dict(request.url.params))
                    return httpx.Response(200, json={"count": -1, "results": []})
            self.search_params.append(dict(request.url.params))
            results = [self._listing_row(d) for d in chosen]
            order = request.url.params.get("orderBy") or "-updatedAt"
            field = order.lstrip("-")
            results.sort(
                key=lambda r: (r.get(field) is None, r.get(field) or 0), reverse=order.startswith("-")
            )
            results = results[: self.search_limit]
            if self.search_page_size:
                page = int(request.url.params.get("page") or 1)
                size = self.search_page_size
                more = len(results) > page * size
                return httpx.Response(
                    200,
                    json={
                        "count": len(results),
                        "next": f"https://archidekt.com/api/decks/v3/?page={page + 1}" if more else None,
                        "results": results[(page - 1) * size : page * size],
                    },
                )
            return httpx.Response(200, json={"count": len(results), "results": results})
        if path == "/api/cards/v2/":
            name = request.url.params.get("name", "").lower()
            page = int(request.url.params.get("pageSize", "25"))
            uids = request.url.params.get("uids")
            edition = request.url.params.get("edition")
            if uids is not None:
                asked = uids.split(",")
                self.uid_lookups.append(asked)
                pool = PRINTINGS + [v for v in CARD_DB.values() if "uid" in v]
                hits = [p for u in asked for p in pool if p["uid"] == u]
                return httpx.Response(200, json={"count": len(hits), "results": hits[: min(page, 60)]})
            if edition is not None:
                number = request.url.params.get("collectorNumber")
                hits = [
                    p
                    for p in PRINTINGS + self._deck_printings()
                    if p["edition"]["editioncode"] == edition
                    and name in p["oracleCard"]["name"].lower()
                    and (number is None or p["collectorNumber"] == number)
                ]
                return httpx.Response(200, json={"results": hits[:page]})
            if request.url.params.get("exact") == "true":
                hit = CARD_DB.get(name) or next(
                    (p for p in self._deck_printings() if p["oracleCard"]["name"].lower() == name), None
                )
                newer = self.newer_printings.get(name, [])
                if hit and "id" not in hit["oracleCard"]:
                    hit = {**hit, "oracleCard": {**hit["oracleCard"], "id": hit["id"]}}
                return httpx.Response(200, json={"results": newer + ([hit] if hit else [])})
            fillers = [
                {"id": 70000 + i, "oracleCard": {"name": f"{name.title()} Lookalike {i}"}} for i in range(30)
            ]
            real = [v for k, v in CARD_DB.items() if name in k]
            return httpx.Response(200, json={"results": (fillers + real)[:page]})
        if len(parts) == 4 and parts[1] == "collection" and parts[2].isdigit() and parts[3] == "v2":
            if int(parts[2]) != self._user_id(who):
                return httpx.Response(400, json=["No public collection found."])
            rows = list(self.collections.get(who, {}).values())
            self.collection_queries.append(dict(request.url.params))
            if self.fail_collection_reads:
                return httpx.Response(503, text="unavailable")
            held = self.hold_whole_binder_reads
            if held is not None and not held.is_set() and request.url.params.get("pageSize") == "200":
                self.collection_queries.pop()
                return self._after(held, request)
            name = request.url.params.get("cardName", "").lower()
            if name:
                rows = [r for r in rows if name in r["card"]["oracleCard"]["name"].lower()]
            order = request.url.params.get("collectionOrderBy")
            if order == "editionDate":
                rows.sort(
                    key=lambda r: r["card"]["edition"]["editioncode"],
                    reverse=request.url.params.get("orderDirection") == "descending",
                )
            else:
                rows.sort(key=lambda r: -r["id"])
            size = int(request.url.params.get("pageSize", "50"))
            page = int(request.url.params.get("page", "1"))
            pages = max(1, -(-len(rows) // size))
            chunk = rows[(page - 1) * size : page * size]
            return httpx.Response(
                200,
                json={
                    "count": len(rows),
                    "results": chunk,
                    "next": f"https://ark.test/api/collection/{parts[2]}/v2/?page={page + 1}"
                    if page < pages
                    else None,
                    "previous": None,
                    "page": page,
                    "totalPages": pages,
                    "tags": [dict(t) for t in self.collection_tag_lists.get(who, {}).values()],
                    "isPublic": False,
                    "owner": {"id": self._user_id(who), "username": who, "avatar": None, "frame": None},
                },
            )
        if path == "/api/collection/v2/" and request.method == "POST":
            body = json.loads(request.content)
            self.collection_posts.append(body)
            if not isinstance(body.get("card"), int) or not isinstance(body.get("quantity"), int):
                return httpx.Response(400, json={"card": ["This field is required."]})
            if self._bad_collection_enum(body):
                return httpx.Response(400, json={"condition": ["A valid integer is required."]})
            if self._bad_record_tags(who, body):
                return httpx.Response(400, json={"tags": ["Invalid pk - object does not exist."]})
            try:
                card = self.printing(body["card"])
            except AssertionError:
                return httpx.Response(400, json={"card": ["Invalid pk - object does not exist."]})
            self.next_coll_id += 1
            row = self._collection_row(self.next_coll_id, card, body)
            if self.new_entry_tags_dropped:
                row["tags"] = []
            self.collections.setdefault(who, {})[row["id"]] = row
            return httpx.Response(201, json=self._entry_answer(row))
        if len(parts) == 4 and parts[1:3] == ["collection", "v2"] and parts[3].isdigit():
            rid = int(parts[3])
            row = self.collections.get(who, {}).get(rid)
            if row is None or request.method not in ("PUT", "PATCH"):
                return httpx.Response(404, json={"detail": "Not found."})
            body = json.loads(request.content)
            if self._bad_collection_enum(body):
                return httpx.Response(400, json={"condition": ["A valid integer is required."]})
            if self._bad_record_tags(who, body):
                return httpx.Response(400, json={"tags": ["Invalid pk - object does not exist."]})
            for key in ("quantity", "modifier", "language", "condition", "tags", "purchasePrice"):
                if key in body:
                    row[key] = body[key]
            row["modifiedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            return httpx.Response(200, json=self._entry_answer(row))
        if path == "/api/collection/tags/" and request.method == "POST":
            body = json.loads(request.content)
            self.collection_tag_writes.append(("POST", path, body))
            mine_tags = self.collection_tag_lists.setdefault(who, {})
            if bad := self._tag_fields_missing(body):
                return bad
            name = body["tagname"]
            if any(t["name"].lower() == name.lower() for t in mine_tags.values()):
                return httpx.Response(400, json={"tagname": ["A tag with this name already exists."]})
            self.next_collection_tag_id += 1
            tag = {"id": self.next_collection_tag_id, "name": name, "color": body["tagcolor"]}
            mine_tags[tag["id"]] = tag
            return httpx.Response(201, json=self._tag_answer(tag))
        if len(parts) == 4 and parts[1:3] == ["collection", "modifyTag"] and parts[3].isdigit():
            mine_tags = self.collection_tag_lists.setdefault(who, {})
            tid = int(parts[3])
            if tid not in mine_tags:
                return httpx.Response(404, json={"detail": "Not found."})
            if request.method == "DELETE":
                self.collection_tag_writes.append(("DELETE", path, None))
                del mine_tags[tid]
                for rec in self.collections.get(who, {}).values():
                    rec["tags"] = [t for t in rec.get("tags") or [] if t != tid]
                return httpx.Response(204)
            if request.method == "PATCH":
                body = json.loads(request.content)
                self.collection_tag_writes.append(("PATCH", path, body))
                if bad := self._tag_fields_missing(body):
                    return bad
                mine_tags[tid].update(name=body["tagname"], color=body["tagcolor"])
                return httpx.Response(200, json=self._tag_answer(mine_tags[tid]))
            return httpx.Response(405)
        if path == "/api/collection/clear/" and request.method == "DELETE":
            if self.fail_collection_clear:
                return httpx.Response(503, text="unavailable")
            self.collection_clears += 1
            self.collections[who] = {}
            return httpx.Response(204)
        if path == "/api/collection/bulk/" and request.method == "DELETE":
            body = json.loads(request.content)
            mine_rows = self.collections.get(who, {})
            for rid in body.get("ids", []):
                mine_rows.pop(int(rid), None)
            return httpx.Response(204)
        if path == "/api/users/follow/" and request.method == "POST":
            body = json.loads(request.content)
            target = body.get("followId")
            if self._username(target) is None:
                return httpx.Response(404, json={"detail": "Not found."})
            follows = self.follows.setdefault(who, set())
            (follows.discard if body.get("unfollow") else follows.add)(int(target))
            return httpx.Response(200, json={"following": not body.get("unfollow")})
        if len(parts) == 4 and parts[1] == "users" and parts[2].isdigit() and parts[3] == "following":
            name = self._username(int(parts[2]))
            ids = sorted(self.follows.get(name or "", set()))
            mine_ids = self.follows.get(who, set())
            results = [
                {"id": i, "username": self._username(i), "avatar": None, "following": i in mine_ids}
                for i in ids
            ]
            return httpx.Response(
                200, json={"count": len(results), "next": None, "previous": None, "results": results}
            )
        if (
            len(parts) == 4
            and parts[1:3] == ["comments", "vote"]
            and parts[3].isdigit()
            and request.method == "PUT"
        ):
            body = json.loads(request.content)
            self.vote_calls.append({"path": path, **body})
            root = int(parts[3])
            if body.get("remove"):
                self.votes.pop((who, root), None)
            else:
                self.votes[(who, root)] = 1 if body.get("up") else 2
            return httpx.Response(200, json={"ok": True})
        if path == "/api/comments/createComment/" and request.method == "POST":
            body = json.loads(request.content)
            parent = body.get("parent")
            text = body.get("text")
            if not isinstance(parent, int) or not isinstance(text, str) or not text.strip():
                return httpx.Response(400, json={"text": ["This field may not be blank."]})
            root = (
                parent
                if parent in self.comments or 300000 <= parent < 400000 or parent in self.forum_threads
                else None
            )
            if parent in self.forum_threads and self.forum_threads[parent].get("locked"):
                return httpx.Response(403, json={"detail": "This thread is locked."})
            if root is None:
                root = next(
                    (r for r, cs in self.comments.items() if any(c["id"] == parent for c in cs)), None
                )
            if root is None:
                return httpx.Response(404, json={"detail": "Not found."})
            self.next_comment_id += 1
            comment = {
                "id": self.next_comment_id,
                "text": text,
                "owner": {"id": self._user_id(who), "username": who, "avatar": None, "frame": None},
                "parent": parent,
                "originalPost": root,
                "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "editedAt": None,
                "points": 0,
                "userInput": 0,
                "childrenCount": 0,
                "children": {"count": 0, "results": []},
                "archived": False,
                "locked": False,
                "type": 4,
            }
            self.comments.setdefault(root, []).append(comment)
            return httpx.Response(201, json=comment)
        if len(parts) == 3 and parts[1] == "comments" and parts[2].isdigit() and request.method == "GET":
            root = int(parts[2])
            forum_thread = self.forum_threads.get(root)
            deck = self.decks.get(root - 300000) if forum_thread is None else None
            if deck is None and forum_thread is None:
                return httpx.Response(404, json={"detail": "Not found."})
            if forum_thread is not None:
                deck = {"id": None, "owner": {"username": forum_thread["owner"]}}
            flat = self.comments.get(root, [])

            def tree(parent: int) -> list[dict[str, Any]]:
                kids = [c for c in flat if c["parent"] == parent]
                return [
                    {
                        **c,
                        "points": c["points"]
                        + sum(1 if v == 1 else -1 for (_u, r), v in self.votes.items() if r == c["id"]),
                        "userInput": self.votes.get((who or "", c["id"]), 0),
                        "childrenCount": len(tree(c["id"])),
                        "children": {"count": 0, "results": tree(c["id"])},
                    }
                    for c in kids
                ]

            top = tree(root)
            total, more = len(top), False
            if self.comment_page_size:
                top.sort(key=lambda c: -c["points"])
                page = int(request.url.params.get("page", "1"))
                size = self.comment_page_size
                more = page * size < total
                top = top[(page - 1) * size : page * size]
            return httpx.Response(
                200,
                json={
                    "id": root,
                    "title": forum_thread["title"] if forum_thread else None,
                    "text": json.dumps({"ops": [{"insert": "First post of " + forum_thread["title"] + "\n"}]})
                    if forum_thread
                    else None,
                    "owner": {
                        "id": self._user_id(deck["owner"]["username"]),
                        "username": deck["owner"]["username"],
                    },
                    "parent": None,
                    "originalPost": None,
                    "deck": {"id": deck["id"]},
                    "childrenCount": total,
                    "children": {
                        "links": {"next": "https://ark.test/next" if more else None, "previous": None},
                        "count": total,
                        "results": top,
                    },
                    "createdAt": "2026-10-01T10:00:00Z",
                    "points": 0,
                    "userInput": 0,
                    "archived": False,
                    "locked": bool(forum_thread and forum_thread.get("locked")),
                    "type": forum_thread["type"] if forum_thread else 4,
                },
            )
        if len(parts) == 4 and parts[1:3] == ["decks", "editors"] and request.method == "DELETE":
            for deck_id, rows in self.editors.items():
                row = next((r for r in rows if str(r["id"]) == parts[3]), None)
                if row is not None:
                    if self.decks.get(deck_id, {}).get("owner", {}).get("username") != who:
                        return httpx.Response(403, json={"detail": "You do not have permission."})
                    rows.remove(row)
                    return httpx.Response(204)
            return httpx.Response(404, json={"detail": "Not found."})
        if len(parts) == 4 and parts[1:3] == ["decks", "relations"] and request.method == "DELETE":
            rid = int(parts[3]) if parts[3].isdigit() else -1
            for d in self.decks.values():
                row = next((c for c in d["cards"] if c.get("id") == rid), None)
                if row is None:
                    continue
                if d["owner"]["username"] != who:
                    return httpx.Response(403, json={"detail": "You do not have permission."})
                d["cards"].remove(row)
                self.relation_deletes.append(rid)
                return httpx.Response(204)
            return httpx.Response(404, json={"detail": "Not found."})
        if len(parts) >= 3 and parts[1] == "decks" and parts[2].isdigit():
            deck = self.decks.get(int(parts[2]))
            mine = deck is not None and deck["owner"]["username"] == who
            if deck is None or (not mine and int(parts[2]) in self.private):
                return httpx.Response(404, json={"detail": "Not found."})
            if len(parts) == 3 and request.method == "GET":
                if self.fail_deck_reads:
                    return httpx.Response(503, json={"detail": "Service unavailable."})
                return httpx.Response(200, json=self._deck_for(deck, who))
            if parts[3:] == ["tagRelations"] and request.method == "GET":
                rels = self.deck_tags.get(deck["id"], [])
                return httpx.Response(200, json={"count": len(rels), "results": [dict(r) for r in rels]})
            if parts[3:] == ["vote"] and request.method == "PUT":
                body = json.loads(request.content)
                self.vote_calls.append({"path": path, **body})
                root = 300000 + deck["id"]
                if body.get("remove"):
                    self.votes.pop((who, root), None)
                else:
                    self.votes[(who, root)] = 1 if body.get("up") else 2
                return httpx.Response(200, json={"ok": True})
            if parts[3:] == ["bookmarks"] and request.method in ("POST", "DELETE"):
                marks = self.bookmarks.setdefault(who, set())
                (marks.add if request.method == "POST" else marks.discard)(deck["id"])
                return httpx.Response(200 if request.method == "POST" else 204, json={"ok": True})
            if not mine:
                return httpx.Response(
                    403, json={"detail": "You do not have permission to perform this action."}
                )
            if parts[3:] == ["logs"] and request.method == "GET":
                if self.deck_logs_answer is not None:
                    return httpx.Response(200, json=self.deck_logs_answer)
                return httpx.Response(200, json=self.deck_logs.get(deck["id"], [])[:100])
            if parts[3:] == ["editors"] and request.method == "GET":
                rows = self.editors.get(deck["id"], [])
                return httpx.Response(200, json={"count": len(rows), "results": [dict(r) for r in rows]})
            if parts[3:] == ["editors"] and request.method == "POST":
                uid = json.loads(request.content).get("user")
                name = self._username(uid) if isinstance(uid, int) else None
                if name is None:
                    return httpx.Response(400, json={"user": ["Invalid pk - object does not exist."]})
                self.next_editor_id += 1
                row = {
                    "id": self.next_editor_id,
                    "user": {"id": uid, "username": name, "avatar": None},
                    "createdBy": {"id": self._user_id(who), "username": who, "avatar": None},
                    "createdAt": "2026-10-10T00:00:00Z",
                }
                self.editors.setdefault(deck["id"], []).append(row)
                return httpx.Response(201, json=row)
            if len(parts) == 3 and request.method == "DELETE":
                del self.decks[deck["id"]]
                self.private.discard(deck["id"])
                self.deck_tags.pop(deck["id"], None)
                self.deleted.append(deck["id"])
                return httpx.Response(204)
            if parts[3:] == ["update"] and request.method == "PATCH":
                if self.fail_deck_update:
                    return httpx.Response(503, json={"detail": "Service unavailable."})
                body = json.loads(request.content)
                self.updates.append({"deck_id": deck["id"], **body})
                for key in (
                    "name",
                    "description",
                    "deckFormat",
                    "edhBracket",
                    "private",
                    "unlisted",
                    "theorycrafted",
                    "game",
                ):
                    if key in body:
                        deck[key] = body[key]
                if "featured" in body:
                    return httpx.Response(403, json={"detail": "You do not have permission."})
                if "customFeatured" in body:
                    deck["customFeatured"] = body.get("customFeatured") or ""
                if "private" in body:
                    (self.private.add if body["private"] else self.private.discard)(deck["id"])
                deck["updatedAt"] = _now_iso() if deck["id"] in self.timed else "2026-10-03T00:00:00Z"
                return httpx.Response(200, json={"id": deck["id"], "name": deck["name"]})
            if parts[3:] == ["modifyCards", "v2"] and request.method == "PATCH":
                held = self.hold_card_writes
                if held is not None and not held.is_set():
                    return self._after(held, request)
                if self.fail_card_writes:
                    return httpx.Response(503, json={"detail": "Service unavailable."})
                body = json.loads(request.content)
                self.patches.append(body)
                if any("cardid" not in e for e in body["cards"]):
                    return httpx.Response(400, json={"cards": [{"cardid": ["This field is required."]}]})
                customs = [e for e in body["cards"] if e.get("customCardId") is not None]
                plain = [e for e in body["cards"] if e.get("customCardId") is None]
                for e in customs:
                    if not self._custom_known(who, e):
                        return httpx.Response(400, json={"detail": "Invalid custom card."})
                if not self.fail_patch_silently:
                    before = {c["id"]: json.loads(json.dumps(c)) for c in deck["cards"]}
                    gone = {r["id"]: r for r in deck.get("customCards") or []}
                    self.apply_custom_patch(deck, customs, who)
                    self._log_customs(deck, customs, gone, who)
                    self.apply_patch(deck, plain)
                    self._log_patch(deck, plain, before, who)
                if self.garble_card_writes > 0:
                    self.garble_card_writes -= 1
                    return httpx.Response(200, text="<html>Saved</html>")
                if self.timeout_card_writes:
                    raise httpx.ReadTimeout("no answer", request=request)
                added = [
                    {"patchId": e["patchId"], "cardId": e["cardid"], "categories": e.get("categories") or []}
                    for e in body["cards"]
                    if e["action"] == "add" and not (e["cardid"] is None and self.custom_adds_dropped)
                ]
                return httpx.Response(201, json={"add": added, "createdCategories": []})
        return httpx.Response(404, json={"detail": "Not found."})

    def printing(self, card_id: int) -> dict[str, Any]:
        for p in PRINTINGS:
            if p["id"] == card_id:
                return {
                    "id": card_id,
                    "collectorNumber": p["collectorNumber"],
                    "edition": {"editioncode": p["edition"]["editioncode"]},
                    "oracleCard": p["oracleCard"],
                }
        for v in CARD_DB.values():
            if v["id"] == card_id:
                return {
                    "id": card_id,
                    "collectorNumber": "1",
                    "edition": {"editioncode": "plst"},
                    "oracleCard": v["oracleCard"],
                    **({"uid": v["uid"]} if "uid" in v else {}),
                }
        for d in self.decks.values():
            for c in d["cards"]:
                if c["card"]["id"] == card_id:
                    return json.loads(json.dumps(c["card"]))
        known = getattr(self, "_known_printings", {}).get(card_id)
        if known:
            return {k: v for k, v in json.loads(json.dumps(known)).items() if k != "options"}
        raise AssertionError(f"unknown printing id {card_id}")

    def ignore_empty_label_or_set(self, entry: dict[str, Any]) -> bool:
        return self.empty_label_ignored and not entry["modifications"]["label"].split(",")[0].strip()

    def _custom_known(self, who: str, e: dict[str, Any]) -> bool:
        if not any(c["id"] == e["customCardId"] for c in self.account.customs.get(who, [])):
            return False
        return e["action"] == "add" or isinstance(e.get("deckRelationId"), int)

    def apply_custom_patch(self, deck: dict[str, Any], entries: list[dict[str, Any]], who: str) -> None:
        rows = deck.setdefault("customCards", [])
        for e in entries:
            assert e["action"] in ("add", "modify", "remove"), e
            assert "patchId" in e and "modifications" in e and e["cardid"] is None, e
            qty = e["modifications"]["quantity"]
            if e["action"] == "add":
                if self.custom_adds_dropped:
                    continue
                card = next(c for c in self.account.customs[who] if c["id"] == e["customCardId"])
                self.next_rel_id += 1
                rows.append(
                    {
                        "id": self.next_rel_id,
                        "quantity": qty,
                        "categories": e.get("categories") or None,
                        "modifier": e["modifications"].get("modifier") or "Normal",
                        "label": e["modifications"].get("label") or ",#656565",
                        "customCmc": e["modifications"].get("customCmc"),
                        "companion": e["modifications"].get("companion") is True,
                        "flippedDefault": e["modifications"].get("flippedDefault") is True,
                        "card": json.loads(json.dumps(card)),
                    }
                )
                continue
            rel = next((r for r in rows if r["id"] == e["deckRelationId"]), None)
            if rel is None:
                continue
            rel["quantity"] = 0 if e["action"] == "remove" else qty
            if e["action"] == "modify":
                rel["categories"] = e.get("categories") or None
                rel["label"] = e["modifications"].get("label") or ",#656565"
                rel["customCmc"] = e["modifications"].get("customCmc")
        deck["customCards"] = [r for r in rows if r["quantity"] > 0]

    def _log_customs(
        self, deck: dict[str, Any], entries: list[dict[str, Any]], before: dict[int, dict[str, Any]], who: str
    ) -> None:
        log = self.deck_logs.setdefault(deck["id"], [])
        for e in entries:
            was = before.get(e.get("deckRelationId"))
            card = (
                was["card"]
                if was
                else next(c for c in self.account.customs[who] if c["id"] == e["customCardId"])
            )
            data = {
                "modifier": e["modifications"].get("modifier", "Normal"),
                "quantity": e["modifications"]["quantity"],
                "categories": e.get("categories") or [],
            }
            log.insert(
                0,
                log_row(e["action"], {}, data, who=who, at=_now_iso(), deck_id=deck["id"], custom=dict(card)),
            )

    def _log_patch(
        self, deck: dict[str, Any], entries: list[dict[str, Any]], before: dict[int, dict[str, Any]], who: str
    ) -> None:
        log = self.deck_logs.setdefault(deck["id"], [])
        for e in entries:
            asked = e["modifications"]
            was = before.get(e.get("deckRelationId"))
            card = was["card"] if was else self.printing(e["cardid"])
            if e["action"] == "modify":
                known = {
                    "quantity": 1,
                    "modifier": "Normal",
                    "label": ",#656565",
                    "customCmc": None,
                    "companion": False,
                    "flippedDefault": False,
                }
                data = {k: asked[k] for k, d in known.items() if k in asked and asked[k] != was.get(k, d)}
                if (e.get("categories") or []) != (was.get("categories") or []):
                    data["categories"] = e.get("categories") or []
                if not data:
                    continue
                data["oldCardId"] = card["id"]
            else:
                data = {
                    "modifier": asked.get("modifier", "Normal"),
                    "quantity": asked["quantity"] or (was or {}).get("quantity", 1),
                    "categories": e.get("categories") or [],
                }
            log.insert(0, log_row(e["action"], card, data, who=who, at=_now_iso(), deck_id=deck["id"]))

    def apply_patch(self, deck: dict[str, Any], entries: list[dict[str, Any]]) -> None:
        by_rel = {c["id"]: c for c in deck["cards"]}
        for e in entries:
            assert e["action"] in ("add", "modify", "remove"), e
            assert "patchId" in e and "modifications" in e, e
            qty = e["modifications"]["quantity"]
            if e["action"] in ("modify", "remove"):
                rel = by_rel[e["deckRelationId"]]
                rel["quantity"] = 0 if e["action"] == "remove" else qty
                if e["action"] == "modify":
                    rel["categories"] = e.get("categories") or None
                    rel["modifier"] = e["modifications"].get("modifier", rel.get("modifier", "Normal"))
                    if "label" in e["modifications"] and not self.ignore_empty_label_or_set(e):
                        rel["label"] = e["modifications"]["label"]
                    if "companion" in e["modifications"]:
                        rel["companion"] = bool(e["modifications"]["companion"])
                    if "flippedDefault" in e["modifications"]:
                        rel["flippedDefault"] = bool(e["modifications"]["flippedDefault"])
                    if "customCmc" in e["modifications"]:
                        rel["customCmc"] = e["modifications"]["customCmc"]
            else:
                self.next_rel_id += 1
                deck["cards"].append(
                    {
                        "id": self.next_rel_id,
                        "quantity": qty,
                        "categories": e.get("categories") or None,
                        "modifier": "Normal"
                        if self.add_rows_lose_finish
                        else e["modifications"].get("modifier", "Normal"),
                        "card": self.printing(self.add_rows_swap_printing.get(e["cardid"], e["cardid"])),
                        "companion": bool(e["modifications"].get("companion")),
                        "flippedDefault": bool(e["modifications"].get("flippedDefault")),
                        **(
                            {"label": e["modifications"]["label"]}
                            if "label" in e["modifications"] and not self.add_rows_lose_label
                            else {}
                        ),
                        **(
                            {"customCmc": e["modifications"]["customCmc"]}
                            if "customCmc" in e["modifications"]
                            else {}
                        ),
                    }
                )
                for cat in e.get("categories") or []:
                    if not any(c["name"] == cat for c in deck["categories"]):
                        deck["categories"].append(
                            {
                                "name": cat,
                                "isPremier": cat in getattr(self, "premier_templates", ()),
                                "includedInDeck": cat != "Maybeboard",
                            }
                        )
        deck["cards"] = [c for c in deck["cards"] if c["quantity"] > 0]
        deck["updatedAt"] = "2026-10-03T00:00:00Z"
