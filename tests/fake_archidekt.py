"""In-memory stand-in for the parts of Archidekt's API the gateway uses.

Shapes follow the handoff's endpoint map and the project's real CSV export
(turned into API-shaped JSON). Nothing here was recorded from archidekt.com.
"""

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
    """The time now (less ``ago`` seconds) as Archidekt writes it: UTC, with microseconds and a "Z"."""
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
    # Names that break a first-page substring search on the real site (verified 2026-10-04):
    "opt": {"id": 9007, "oracleCard": {"name": "Opt"}},
    "swamp": {"id": 9008, "oracleCard": {"name": "Swamp"}},
    # a two-faced card with a picture per face (Archidekt's oracleCard carries Scryfall's layout)
    "delver of secrets // insectile aberration": {
        "id": 9009,
        "uid": "11bf83bb-c95b-4b4f-9a56-ce7a1816307a",
        "oracleCard": {"name": "Delver of Secrets // Insectile Aberration", "layout": "transform"},
    },
    "acidic slime": {"id": 9010, "oracleCard": {"name": "Acidic Slime"}},
}


# Specific printings, in the live search-result shape (ids, set codes, numbers, options and
# Scryfall uids as Archidekt returned them on 2026-10-05).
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
        "uid": "00000000-0000-4000-8000-000000124026",  # placeholder, not the real Scryfall id
        "oracleCard": {"name": "Sol Ring"},
        "edition": {"editioncode": "sld"},
        "collectorNumber": "1074",
        "options": ["Etched"],  # an etched-only printing: a Foil row cannot move onto it
    },
    {
        "id": 124027,
        "uid": "00000000-0000-4000-8000-000000124027",  # placeholder, not the real Scryfall id
        "oracleCard": {"name": "Sol Ring"},
        "edition": {"editioncode": "sld"},
        "collectorNumber": "1075",
        # a printing in every finish, so a wrong finish choice shows up (an etched-only printing
        # hid an etched-read-as-foil bug on the import path)
        "options": ["Normal", "Foil", "Etched"],
    },
]


class FakeArchidekt:
    def __init__(self) -> None:
        cards = parse_export(FIXTURE.read_text(encoding="utf-8"))
        self.users = {
            "alice": {"password": "pw-alice", "id": 77, "decks": [42]},
            "amy": {"password": "pw-amy", "id": 78, "decks": [43]},
        }
        # token -> username, for access tokens (JWT-shaped, see issue_access) and refresh tokens
        # ("ref-<name>") alike, so clearing it forgets the whole session as the real site would.
        self.tokens: dict[str, str] = {}
        self.access_ttl = 3600  # live access JWTs expire 3600 s after issue (verified 2026-10-05)
        self.issue_refresh = True  # login answers with a refresh token
        self.refresh_calls = 0
        # the account-wide lists and community routes of parity release 2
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
        self.uid_lookups: list[list[str]] = []  # each uids= card lookup's Scryfall ids
        self.collection_posts: list[dict[str, Any]] = []  # the bodies of collection creates, as sent
        self.collection_queries: list[dict[str, str]] = []  # each collection listing's query, as sent
        # Answers given before the normal handling, one per request, in order: an int status (with
        # an optional Retry-After) or an exception to raise, e.g. httpx.ReadTimeout.
        self.inject: list[tuple[int | Exception, str | None]] = []
        self.patches: list[dict[str, Any]] = []
        self.fail_patch_silently = False
        self.fail_card_writes = False  # PATCH modifyCards answers 503
        # this many PATCH modifyCards are saved but answered 200 with a body that is not JSON
        self.garble_card_writes = 0
        # set to an unset threading.Event: PATCH modifyCards waits for it (a slow save, held open)
        # without holding up the gateway's other requests (_after)
        self.hold_card_writes: Any = None
        # PATCH modifyCards is saved but never answered: the write landed and the gateway times out
        self.timeout_card_writes = False
        # the same for a folder delete (deleteItems), waited for without holding up the gateway's
        # other requests (_after)
        self.hold_folder_deletes: Any = None
        # the same for the whole-Binder read's pages (pageSize 200, binder_prices.BINDER_PAGE_SIZE),
        # so the page's own first rows still answer
        self.hold_whole_binder_reads: Any = None
        # Faults a verify must catch: added rows stored without their finish, or with another
        # printing of the same card (card id -> card id to store instead).
        self.add_rows_lose_finish = False
        self.empty_label_ignored = False
        self.add_rows_swap_printing: dict[int, int] = {}
        self.add_rows_lose_label = False
        # name -> printings the exact-name search lists before the card's own, newest first, as
        # the live site puts a set still in preview ahead of the released ones
        self.newer_printings: dict[str, list[dict[str, Any]]] = {}
        self.create_returns_full_deck = True  # live Archidekt does not (verified 2026-10-05)
        # whether the New deck request's parentFolder places the deck (not tried live: the gateway
        # moves the deck there when the read-back shows it is not)
        self.create_honours_folder = False
        self.last_create_body: dict[str, Any] = {}
        self.fail_deck_reads = False  # signed-in deck reads answer 503
        self.fail_collection_reads = False  # collection listings answer 503
        # a fault the custom card apply must catch: an add of a custom card answers 200 and
        # leaves the deck as it was
        self.custom_adds_dropped = False
        self.next_rel_id = 2000
        self.next_deck_id = 100
        self.private = {43}  # deck ids that need the owner's session
        # Archidekt's own change log per deck (GET /decks/{id}/logs/), as a test sets it, or a whole
        # answer to give as it is; and the removed card rows deleted for good (DELETE relations)
        self.deck_logs: dict[int, list[dict[str, Any]]] = {}
        self.deck_logs_answer: Any = None
        self.relation_deletes: list[int] = []
        self.next_folder_id = 500
        self.folders: dict[str, list[dict[str, Any]]] = {}  # username -> folders under their root
        self.deck_folder: dict[int, int] = {}  # deck id -> folder id (decks not listed sit in root)
        # card packages: folder id -> [{id, name}] (Archidekt lists them with a folder's decks,
        # flagged cardPackage); a folder's listing comes back folder_page_size rows a page
        self.packages: dict[int, list[dict[str, Any]]] = {}
        self.folder_page_size = 60
        self.folder_deletes: list[dict[str, Any]] = []
        self.folder_details_fail: set[int] = set()  # folders whose listing answers 500
        self.fail_deck_update = False
        self.updates: list[dict[str, Any]] = []  # bodies of PATCH /decks/{id}/update/, with deck_id
        # POST /decks/copy/ answers 503 (True), or this status (401: the session is no longer accepted)
        self.fail_backup: bool | int = False
        # Copies made here (POST /decks/copy/) carry createdAt and updatedAt as the time they were
        # made, in Archidekt's "...Z" form with fractions, and an update moves their updatedAt to
        # its own time (inferred, not seen live). Every other deck keeps its fixed times.
        self.timed: set[int] = set()
        # Like the real site: the old owner= filter is ignored and every deck comes back.
        self.ignore_owner_username = False
        # Suspected live behaviour (unverified): the ownerUsername listing leaves the owner's
        # private decks out, while an authenticated ownerId listing includes them.
        self.username_listing_hides_private = False
        self.list_auth_schemes: list[str] = []  # Authorization scheme of each /decks/v3/ call
        self.search_params: list[dict[str, str]] = []  # query of each /decks/v3/ call
        self.search_page_size = 0  # 0: a search comes on one page; else paged like Archidekt (60)
        # The member's Collection (username -> record id -> record in the v2 listing shape), and the
        # social state: follows (username -> user ids), bookmarks (username -> deck ids), votes
        # ((username, comment root) -> 1 up / 2 down) and comment threads (root id -> comments).
        self.collections: dict[str, dict[int, dict[str, Any]]] = {}
        self.next_coll_id = 5000
        # The collection's own tags (parity release 3; routes from archidekt.com's scripts, bodies
        # the gateway's guess: {name, color}): username -> tag id -> {id, name, color}. A record's
        # ``tags`` holds tag ids. The listing sends the member's tags as its top-level ``tags``.
        self.collection_tag_lists: dict[str, dict[int, dict[str, Any]]] = {}
        self.next_collection_tag_id = 300
        self.collection_clears = 0  # DELETE /collection/clear/ calls answered
        self.fail_collection_clear = False  # the clear answers 503 and removes nothing
        self.collection_tag_writes: list[tuple[str, str, dict[str, Any] | None]] = []
        self.follows: dict[str, set[int]] = {}
        self.bookmarks: dict[str, set[int]] = {}
        self.editors: dict[int, list[dict[str, Any]]] = {}  # deck id -> collaborator rows
        self.next_editor_id = 900
        self.votes: dict[tuple[str, int], int] = {}
        self.vote_calls: list[dict[str, Any]] = []  # path and body of each vote PUT
        self.comments: dict[int, list[dict[str, Any]]] = {}  # thread root -> flat list of comments
        self.comment_page_size = 0  # 0: a thread comes on one page; else paged by points
        # The forum (forum.py): its pages' data as Archidekt's forum scripts read it, and its
        # threads, whose comments are kept in ``comments`` like a deck's. forum_page_changed: the
        # pages come without their data, as after a site update the gateway does not know.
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
        self.forum_page_size = 0  # 0: a section's threads come on one page; else paged
        self.site_pages: list[tuple[str, dict[str, str]]] = []
        self.next_comment_id = 800000
        # Hand actions added 2026-10-07: global deck tags (id -> name), each deck's tag relations
        # (deck id -> [{id, tag, name, position}]), deleted deck ids and massUpdate bodies.
        self.tags: dict[int, str] = {1: "budget", 2: "tribal", 3: "Spicy"}
        self.tag_creates = 0
        self.deck_tags: dict[int, list[dict[str, Any]]] = {}
        self.next_tag_rel_id = 90000
        self.deleted: list[int] = []
        self.mass_updates: list[dict[str, Any]] = []
        # Deck categories (2026-10-21, CATEGORIES-RESEARCH.md): each gets a record id on first read,
        # as live decks carry one; PATCH /decks/category/{id}/ bodies, as sent, land here.
        self.next_category_id = 70000
        self.category_patches: list[dict[str, Any]] = []
        # Faults a verify must catch: a rename whose cards keep the old name (the research expects
        # them to follow; only a live test can say), and flags the server does not keep.
        self.category_rename_leaves_cards = False
        self.category_flags_ignored = False
        # Create and delete (2026-10-22, the parity research): POST /decks/createCategory/ bodies
        # and the ids sent to DELETE /decks/category/{id}/ land here. ``category_no_record`` names
        # categories kept without a record id (Archidekt's default Sideboard or Maybeboard until
        # someone creates one); a create of that name gives it its record. A DELETE of a category
        # that still holds cards is recorded in ``category_deletes_with_cards`` (the site never
        # sends one, and what the live server does with it is unknown) and refused here.
        self.category_creates: list[dict[str, Any]] = []
        self.category_deletes: list[int] = []
        self.category_deletes_with_cards: list[int] = []
        self.category_no_record: set[str] = set()
        self.category_create_ignored = False
        # a create for a record-less default that adds a second category of that name instead of
        # giving the first its record (what the live site does is not known)
        self.category_create_duplicates = False
        self.category_delete_ignored = False
        self.transport = httpx.MockTransport(self.handle)

    def _category_write(self, request: httpx.Request, who: str, cid: int) -> httpx.Response:
        """PATCH /decks/category/{id}/ as archidekt.com's deck editor sends it (its bundle, read
        2026-10-21): the whole category {name, includedInDeck, includedInPrice, isPremier, id}.
        Behaves as the research expects, which only a live test can confirm: the rename is in
        place, every card in the category follows the new name, and the flags are kept. A partial
        body is refused here (only the full body is proven), and so is a name the deck already has
        (whether the live site refuses or merges is not known; the gateway never sends one)."""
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
        """POST /decks/createCategory/ as archidekt.com's category form sends it (its category
        service, read 2026-10-21/22): ``{name, includedInDeck, includedInPrice, isPremier, id: null,
        deck}``. A name the deck has is refused as the site's form refuses it."""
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
        """Give a deck a row of a card taken out of it, as Archidekt keeps one: in the deck JSON's
        cards with ``deletedAt`` set (the gateway's reading of the payload, archidekt.parse_deck).
        ``name`` is a card already in one of the fake's decks. Returns the row's id."""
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
        """Give a deck a maybeboard / sideboard row (a category not counted in the deck) holding
        ``name``, a printing already known to the fake."""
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

    # -- collection and social helpers -------------------------------------------------------------
    def _user_id(self, who: str) -> int:
        return int(self.users[who]["id"])

    def _username(self, user_id: int) -> str | None:
        return next((n for n, u in self.users.items() if u["id"] == user_id), None)

    def owned_count(self, who: str, oracle_name: str) -> int:
        """Copies of a card (any printing) in a member's collection: what the deck JSON's per-card
        ``owned`` reports for the session that reads the deck (reported, not verified live)."""
        return sum(
            r["quantity"]
            for r in self.collections.get(who, {}).values()
            if r["card"]["oracleCard"]["name"].lower() == oracle_name.lower()
        )

    def _category_ids(self, deck: dict[str, Any]) -> None:
        """Give each of a deck's categories the record id and price flag a live deck carries (the
        live fixtures' shape: id, name, isPremier, includedInDeck, includedInPrice). Kept on the
        stored deck, so the id stays the same from read to read."""
        for c in deck["categories"]:
            if c.get("name") in self.category_no_record:
                c["id"] = None
                continue
            if not isinstance(c.get("id"), int):
                self.next_category_id += 1
                c["id"] = self.next_category_id
            c.setdefault("includedInPrice", c.get("includedInDeck") is not False)

    def _deck_for(self, deck: dict[str, Any], who: str | None) -> dict[str, Any]:
        """A deck as the live JSON carries it for one session: owner id, social fields and the
        per-card ``owned`` count."""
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
        if out["id"] in self.account.help:  # the deck's help request (parity release 2)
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
            # numbers, as archidekt.com's site sends and reads them (EN = 1, NM = 1)
            "language": body.get("language") or 1,
            "condition": body.get("condition") or 1,
            "tags": body.get("tags") or [],
            "purchasePrice": body.get("purchasePrice"),
            "createdAt": now,
            "modifiedAt": now,
        }

    def _bad_record_tags(self, who: str, body: dict[str, Any]) -> bool:
        """A record's tags are the member's own collection tag ids (the gateway's reading; not seen
        live): anything else is refused as a bad id."""
        if "tags" not in body or body["tags"] is None:
            return False
        tags = body["tags"]
        mine_tags = self.collection_tag_lists.get(who, {})
        return not isinstance(tags, list) or any(
            isinstance(t, bool) or not isinstance(t, int) or t not in mine_tags for t in tags
        )

    @staticmethod
    def _bad_collection_enum(body: dict[str, Any]) -> bool:
        """A record's condition and language are numbers on Archidekt (its site's tables: condition
        1-5, language 1-11). Inferred, not seen live: text such as "NM" is refused like this."""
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
        """Answer ``request`` once ``held`` is set (or after 15 s), letting the event loop run."""
        for _ in range(150):
            if held.is_set():
                break
            await asyncio.sleep(0.1)
        held.set()
        return self.handle(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport)

    def issue_access(self, name: str) -> str:
        """An unsigned JWT-shaped access token carrying ``exp`` (the gateway reads it to refresh
        ahead of expiry) and a counter so each one is distinct."""
        now = int(time.time())
        header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
        claims = {"token_type": "access", "exp": now + self.access_ttl, "iat": now, "n": len(self.tokens)}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
        token = f"{header}.{payload}.sig"
        self.tokens[token] = name
        return token

    def expire_access_tokens(self) -> None:
        """Forget every access token but keep the refresh tokens (an hour has passed)."""
        for token in [t for t in self.tokens if "." in t]:
            del self.tokens[token]

    def _who(self, token: str) -> str | None:
        name = self.tokens.get(token)
        if name is None or "." not in token:
            return None  # refresh tokens never sign a request in
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return name if claims["exp"] > time.time() else None

    def bump(self, deck_id: int) -> None:
        """Simulate an edit made elsewhere (changes the fingerprint)."""
        self.decks[deck_id]["cards"][0]["quantity"] += 1
        self.decks[deck_id]["updatedAt"] = "2026-10-02T00:00:00Z"

    def know_printing(self, card_id: int, name: str, set_code: str, number: str) -> None:
        """Make a printing no deck here holds known to the card search, as the live site knows
        every printed card (a printing picked from Scryfall's list, say)."""
        self._deck_printings()
        self._known_printings[card_id] = {
            "id": card_id,
            "oracleCard": {"name": name},
            "edition": {"editioncode": set_code},
            "collectorNumber": number,
            "options": ["Normal"],
        }

    def _deck_printings(self) -> list[dict[str, Any]]:
        """The printings the decks here hold or have held, in the card-search result shape
        (``options`` as the row's finish plus Normal), deduplicated by card id. A card taken out of
        every deck stays known: the live site knows every printed card, so a removal can be undone
        with an ``add`` without a backup copy keeping the printing around."""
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

    def _listing_row(self, d: dict[str, Any]) -> dict[str, Any]:
        """One row of the ``/decks/v3/`` listing (and of the precon listing) for a stored deck."""
        return {
            "id": d["id"],
            "name": d["name"],
            "owner": {"id": self.users[d["owner"]["username"]]["id"], **d["owner"]},
            "updatedAt": d["updatedAt"],
            "deckFormat": 3,
            "private": d["id"] in self.private,
            # Live listings carry the deck's folder (verified 2026-10-05); decks in the
            # root folder are reported here as null.
            "parentFolderId": self.deck_folder.get(d["id"]),
            "parentFolderName": self._folder_name(d["owner"]["username"], self.deck_folder.get(d["id"])),
            # Listing extras as the live v3 rows carry them (seen 2026-10-05).
            "size": sum(c["quantity"] for c in d["cards"]),
            "edhBracket": d.get("edhBracket"),
            "colors": d.get("colors") or {"W": 0, "U": 12, "B": 0, "R": 0, "G": 14},
            "featured": d.get("featured") or "",
            "tags": ([{"id": 1, "name": "ramp"}, {"id": 2, "name": "sea monsters"}] if d["id"] == 42 else []),
        }

    def _site_page(self, path: str, params: dict[str, str]) -> httpx.Response:
        """archidekt.com's own forum pages: HTML carrying their data as Next.js does."""
        self.site_pages.append((path, params))
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if len(parts) == 2 and parts[0] == "u":
            # A user's profile page. Its data's layout on archidekt.com is NOT recorded: this is the
            # fake's own guess (the user object one level down, beside other people's names), and
            # the gateway looks for the user wherever the object sits (archidekt.find_user).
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
                    # the thread's direct replies, as the thread itself counts them (a comment's
                    # childrenCount is its own children's; Archidekt's thread view shows "Replies
                    # N" from it and loads children while fewer are held)
                    "childrenCount": len([c for c in self.comments.get(tid, []) if c["parent"] == tid]),
                    "points": 3,
                    # two hours before now, so the list reads "2 h ago" whatever the day (a fixed date
                    # turned into a plain date a week later)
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
            self._deck_printings()  # remember every printing before a write may take it out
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
            # Live shape (verified 2026-10-05): {"refresh"} -> 200 {"access", "access_token_expiration"};
            # the refresh token is not rotated. A refresh token the site does not know gets 401.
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
        # Like the real site: only the JWT scheme signs a request in; "Bearer <token>" is treated
        # as anonymous (verified live 2026-10-05), which hides the owner's private decks.
        scheme, _, token = auth.partition(" ")
        who = self._who(token) if scheme == "JWT" else None
        parts = path.strip("/").split("/")
        # anonymous read of a public deck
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
        # The deck listing answers anonymous callers too (the public deck search; verified live
        # 2026-10-07); private decks are dropped from it further down.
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
                # a folder sits under the root unless it names another folder as its "parent"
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
                        # the site's own check ("Cannot move folder into itself")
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
            # Inferred: Archidekt's tag list is its own; its deck page never creates a tag, and a
            # member creating one is refused like this (the 403 a member saw on adding a new tag).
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
            # the account's category templates are answered by self.account above; anything it
            # leaves unanswered is a request the gateway should never send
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
                private=body["private"],
                createdAt=_now_iso(),
            )
            copy["updatedAt"] = copy["createdAt"]
            for cat in copy["categories"]:  # the copy's categories are records of their own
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
            # Archidekt honours ownerUsername and ownerId and ignores owner/ownerexact (verified
            # live for ownerUsername). Private decks are only visible to their owner's session.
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
            # The public deck search sends name= (a substring of the deck name; verified live
            # 2026-10-07) and deckFormat=; both narrow the listing.
            name = request.url.params.get("name")
            if name:
                chosen = [d for d in chosen if name.lower() in d["name"].lower()]
            fmt = request.url.params.get("deckFormat")
            if fmt is not None:
                chosen = [d for d in chosen if str(3) == fmt]
            # commanderName matches only a commander's full name: a part of it ("Krenko") finds
            # nothing, answered with count -1 (seen live 2026-10-08).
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
            # orderBy sorts the listing: a "-" first means the biggest or newest first; without
            # it the other way round (the ordering parameter's two forms)
            order = request.url.params.get("orderBy") or "-updatedAt"
            field = order.lstrip("-")
            results.sort(
                key=lambda r: (r.get(field) is None, r.get(field) or 0), reverse=order.startswith("-")
            )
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
            # name= is a substring search over a huge card pool; exact=true returns exact oracle
            # names only. Without exact, thirty look-alike printings crowd out the real card the
            # way "Opt" and "Swamp" drown on the real site.
            name = request.url.params.get("name", "").lower()
            page = int(request.url.params.get("pageSize", "25"))
            uids = request.url.params.get("uids")
            edition = request.url.params.get("edition")
            if uids is not None:
                # a comma-separated list, at most 60 a page, as the live site answers (2026-11-10)
                asked = uids.split(",")
                self.uid_lookups.append(asked)
                pool = PRINTINGS + [v for v in CARD_DB.values() if "uid" in v]
                hits = [p for u in asked for p in pool if p["uid"] == u]
                return httpx.Response(200, json={"count": len(hits), "results": hits[: min(page, 60)]})
            if edition is not None:  # live: lower-case set codes only; name stays a substring match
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
                # every card some deck here holds exists on Archidekt too, so a list exported from
                # a deck can be re-created (the live site knows every printed card)
                hit = CARD_DB.get(name) or next(
                    (p for p in self._deck_printings() if p["oracleCard"]["name"].lower() == name), None
                )
                newer = self.newer_printings.get(name, [])
                if hit and "id" not in hit["oracleCard"]:  # the oracle id: the printing's own, here
                    hit = {**hit, "oracleCard": {**hit["oracleCard"], "id": hit["id"]}}
                return httpx.Response(200, json={"results": newer + ([hit] if hit else [])})
            fillers = [
                {"id": 70000 + i, "oracleCard": {"name": f"{name.title()} Lookalike {i}"}} for i in range(30)
            ]
            real = [v for k, v in CARD_DB.items() if name in k]
            return httpx.Response(200, json={"results": (fillers + real)[:page]})
        # -- the member's Collection (routes as archidekt.com's collection page uses them) ------
        if len(parts) == 4 and parts[1] == "collection" and parts[2].isdigit() and parts[3] == "v2":
            if int(parts[2]) != self._user_id(who):
                return httpx.Response(400, json=["No public collection found."])
            rows = list(self.collections.get(who, {}).values())
            self.collection_queries.append(dict(request.url.params))
            if self.fail_collection_reads:
                return httpx.Response(503, text="unavailable")
            held = self.hold_whole_binder_reads
            if held is not None and not held.is_set() and request.url.params.get("pageSize") == "200":
                self.collection_queries.pop()  # counted once, when answered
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
            self.collections.setdefault(who, {})[row["id"]] = row
            return httpx.Response(201, json=row)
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
            return httpx.Response(200, json=row)
        if path == "/api/collection/tags/" and request.method == "POST":
            body = json.loads(request.content)
            self.collection_tag_writes.append(("POST", path, body))
            mine_tags = self.collection_tag_lists.setdefault(who, {})
            name = body.get("name")
            if not isinstance(name, str) or not name.strip() or not isinstance(body.get("color"), str):
                return httpx.Response(400, json={"name": ["This field is required."]})
            if any(t["name"].lower() == name.lower() for t in mine_tags.values()):
                return httpx.Response(400, json={"name": ["A tag with this name already exists."]})
            self.next_collection_tag_id += 1
            tag = {"id": self.next_collection_tag_id, "name": name, "color": body["color"]}
            mine_tags[tag["id"]] = tag
            return httpx.Response(201, json=dict(tag))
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
                for key in ("name", "color"):
                    if isinstance(body.get(key), str) and body[key].strip():
                        mine_tags[tid][key] = body[key]
                return httpx.Response(200, json=dict(mine_tags[tid]))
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
        # -- social: follow, following list, votes, comments ---------------------------------------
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
                        # a comment's score and the reader's vote come from the votes (same store
                        # as a deck's like, whose thread root is a comment too)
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
                # paged as Archidekt pages a thread: most points first, ``page`` of ``comment_page_size``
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
            # removes one card row of a deck for good (the site's _app script; not checked live)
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
                # the deck page's like: PUT /api/decks/{id}/vote/ {up, remove}; the deck's points
                # and the reader's vote live on its thread root, as the deck JSON reports them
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
                # Archidekt's change log of a deck. The layout of its answer is NOT recorded: this
                # page shape and the entries' fields (deck_logs, set by a test) are the fake's guess.
                if self.deck_logs_answer is not None:
                    return httpx.Response(200, json=self.deck_logs_answer)
                entries = self.deck_logs.get(deck["id"], [])
                page = int(dict(request.url.params).get("page", "1"))
                size = 25
                chunk = entries[(page - 1) * size : page * size]
                more = page * size < len(entries)
                return httpx.Response(
                    200,
                    json={
                        "count": len(entries),
                        "next": f"page={page + 1}" if more else None,
                        "results": chunk,
                    },
                )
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
                    # Inferred: featured is Archidekt's own automatic pick, not the member's to set
                    return httpx.Response(403, json={"detail": "You do not have permission."})
                if "customFeatured" in body:
                    # the site's "Set Deck Image": a card art URL, or "" for its automatic pick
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
                customs = [e for e in body["cards"] if e.get("customCardId") is not None]
                plain = [e for e in body["cards"] if e.get("customCardId") is None]
                for e in customs:
                    if not self._custom_known(who, e):
                        return httpx.Response(400, json={"detail": "Invalid custom card."})
                if not self.fail_patch_silently:
                    self.apply_custom_patch(deck, customs, who)
                    self.apply_patch(deck, plain)
                if self.garble_card_writes > 0:
                    self.garble_card_writes -= 1
                    return httpx.Response(200, text="<html>Saved</html>")
                if self.timeout_card_writes:
                    raise httpx.ReadTimeout("no answer", request=request)
                return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "Not found."})

    def printing(self, card_id: int) -> dict[str, Any]:
        """The card object for a printing id: a CARD_DB card, or a printing seen in any deck
        (so a removed row can be added back by its id, as a restore does)."""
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
                    # a real set code (The List), not a placeholder: the seeded pages show it
                    "edition": {"editioncode": "plst"},
                    "oracleCard": v["oracleCard"],
                    **({"uid": v["uid"]} if "uid" in v else {}),
                }
        for d in self.decks.values():
            for c in d["cards"]:
                if c["card"]["id"] == card_id:
                    return json.loads(json.dumps(c["card"]))
        known = getattr(self, "_known_printings", {}).get(card_id)
        if known:  # a printing every deck here has since let go of (the live site still knows it)
            return {k: v for k, v in json.loads(json.dumps(known)).items() if k != "options"}
        raise AssertionError(f"unknown printing id {card_id}")

    def ignore_empty_label_or_set(self, entry: dict[str, Any]) -> bool:
        """A fault a verify must catch: a modify with an empty label (no name, as the site's own
        ",#656565") leaves the old tag."""
        return self.empty_label_ignored and not entry["modifications"]["label"].split(",")[0].strip()

    def _custom_known(self, who: str, e: dict[str, Any]) -> bool:
        """A custom card entry names one of the writer's own custom cards (the account fake's)
        and, for a modify or remove, one of the deck's custom rows."""
        if not any(c["id"] == e["customCardId"] for c in self.account.customs.get(who, [])):
            return False
        return e["action"] == "add" or isinstance(e.get("deckRelationId"), int)

    def apply_custom_patch(self, deck: dict[str, Any], entries: list[dict[str, Any]], who: str) -> None:
        """Custom card entries, in the site's shape (_app.js module 71983 ``add`` and
        ``prepareSave``): customCardId instead of cardid; a modify or remove names the row by
        deckRelationId. The rows go to the deck JSON's ``customCards``, as the site reads them."""
        rows = deck.setdefault("customCards", [])
        for e in entries:
            assert e["action"] in ("add", "modify", "remove"), e
            assert "patchId" in e and "modifications" in e and not e.get("cardid"), e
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
                        "companion": False,
                        "flippedDefault": False,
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

    def apply_patch(self, deck: dict[str, Any], entries: list[dict[str, Any]]) -> None:
        """Apply entries in the reference shape: action add|modify|remove, cardid, deckRelationId,
        modifications.quantity. A modify also sets the row's categories (an empty list reads back
        as null, as the live site sends it) and finish."""
        by_rel = {c["id"]: c for c in deck["cards"]}
        for e in entries:
            assert e["action"] in ("add", "modify", "remove"), e
            assert "patchId" in e and "modifications" in e, e
            qty = e["modifications"]["quantity"]
            if e["action"] in ("modify", "remove"):
                rel = by_rel[e["deckRelationId"]]
                rel["quantity"] = 0 if e["action"] == "remove" else qty
                if e["action"] == "modify":  # a modify carries the row's categories and finish too
                    rel["categories"] = e.get("categories") or None
                    rel["modifier"] = e["modifications"].get("modifier", rel.get("modifier", "Normal"))
                    if "label" in e["modifications"] and not self.ignore_empty_label_or_set(e):
                        rel["label"] = e["modifications"]["label"]  # the colour tag, "Name,#rrggbb"
                    if "companion" in e["modifications"]:
                        rel["companion"] = bool(e["modifications"]["companion"])
                    if "flippedDefault" in e["modifications"]:
                        rel["flippedDefault"] = bool(e["modifications"]["flippedDefault"])
                    if "customCmc" in e["modifications"]:  # the deck's own mana value for the row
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
                        # an add may carry the colour tag and the deck's own mana value, as a
                        # modify does (a restore re-adding a row sends them; not checked live)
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
                        # A category named for the first time appears on the deck. Maybeboard is
                        # not counted in the deck on archidekt.com (verified on existing decks
                        # 2026-10-07); whether a brand-new deck gets that flag the same way is
                        # not verified live.
                        # premier_templates: whether archidekt.com gives a new category the
                        # Premier flag of the member's template of that name is NOT verified live;
                        # a test sets it to check the gateway notices if it does.
                        deck["categories"].append(
                            {
                                "name": cat,
                                "isPremier": cat in getattr(self, "premier_templates", ()),
                                "includedInDeck": cat != "Maybeboard",
                            }
                        )
        deck["cards"] = [c for c in deck["cards"] if c["quantity"] > 0]
        deck["updatedAt"] = "2026-10-03T00:00:00Z"
