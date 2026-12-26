from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .archidekt import DECK_ID_RE, SEARCH_PATH, ArchidektError, rich_doc
from .digits import is_digits

if TYPE_CHECKING:
    from .archidekt import ArchidektClient

HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")
REPORT_TYPES = ("Deck", "Card", "Custom card", "Comment")
CUSTOM_CARD_FIELDS = (
    "cmc",
    "frontName",
    "frontManaCost",
    "frontText",
    "frontPower",
    "frontToughness",
    "frontLoyalty",
    "frontTypes",
    "frontSubTypes",
    "frontSuperTypes",
    "frontImageUrl",
    "frontArtistName",
    "hasBack",
    "backName",
    "backManaCost",
    "backText",
    "backPower",
    "backToughness",
    "backLoyalty",
    "backTypes",
    "backSubTypes",
    "backSuperTypes",
    "backImageUrl",
    "backArtistName",
    "setCode",
    "collectorNumber",
)
PROFILE_KEYS = ("bio", "avatar", "contactable", "newsletterable", "comment_notification_emailable")
COLLECTION_KEYS = ("is_collection_public",)
ACCOUNT_SETTING_KEYS = (
    "deckView",
    "deckStack",
    "deckSorting",
    "deckPrices",
    "searchUnique",
    "noUseDefaultCategories",
    "searchGame",
    "show_custom_uploads",
    "noArchidektNotifications",
)


def _id(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ArchidektError("contract", f"{what} is not a number.")
    return value


def _deck(deck_id: Any) -> str:
    if not DECK_ID_RE.fullmatch(str(deck_id)):
        raise ArchidektError("contract", "Deck ID is not a number.")
    return str(deck_id)


def _rows(body: Any, *keys: str) -> list[dict[str, Any]]:
    rows = body
    if isinstance(body, dict):
        rows = next((body[k] for k in keys if isinstance(body.get(k), list)), None)
    if not isinstance(rows, list):
        raise ArchidektError("contract", "Unexpected list shape.")
    return [r for r in rows if isinstance(r, dict)]


class AccountRequests:
    async def templates(self: ArchidektClient, token: str) -> list[dict[str, Any]]:
        return _rows(await self._request("GET", "/users/category/", token=token, fresh=True), "results")

    @staticmethod
    def _template_body(fields: dict[str, Any]) -> dict[str, Any]:
        name = fields.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ArchidektError("contract", "Template name is empty.")
        flags = ("includedInDeck", "includedInPrice", "isPremier")
        if any(not isinstance(fields.get(k), bool) for k in flags):
            raise ArchidektError("contract", "Template switches must be true or false.")
        return {"name": name, **{k: fields[k] for k in flags}}

    async def create_template(self: ArchidektClient, token: str, fields: dict[str, Any]) -> Any:
        body = {**AccountRequests._template_body(fields), "id": None}
        return await self._request("POST", "/users/category/", token=token, json_body=body)

    async def update_template(
        self: ArchidektClient, token: str, template_id: int, fields: dict[str, Any]
    ) -> Any:
        tid = _id(template_id, "template ID")
        body = {**AccountRequests._template_body(fields), "id": tid}
        return await self._request("PATCH", f"/users/category/{tid}/", token=token, json_body=body)

    async def delete_template(self: ArchidektClient, token: str, template_id: int) -> None:
        await self._request("DELETE", f"/users/category/{_id(template_id, 'template ID')}/", token=token)

    async def default_categories(self: ArchidektClient, token: str, page: int = 1) -> dict[str, Any]:
        body = await self._request(
            "GET", "/users/globalCategory/", token=token, params={"page": max(1, int(page))}, fresh=True
        )
        if not isinstance(body, dict) or not isinstance(body.get("cards"), list):
            raise ArchidektError("contract", "Unexpected default categories shape.")
        return body

    async def set_default_categories(
        self: ArchidektClient, token: str, oracle_card_id: int, names: list[str]
    ) -> Any:
        if not isinstance(names, list) or any(not isinstance(n, str) or not n.strip() for n in names):
            raise ArchidektError("contract", "Category names must be text.")
        oid = _id(oracle_card_id, "card ID")
        return await self._request(
            "POST", f"/users/globalCategory/oracleCard/{oid}/", token=token, json_body={"categories": names}
        )

    async def color_tags(self: ArchidektClient, token: str) -> list[dict[str, Any]]:
        return _rows(await self._request("GET", "/decks/colorTags/", token=token, fresh=True), "results")

    @staticmethod
    def _tag_body(name: Any, color: Any, what: str = "Color tag") -> dict[str, Any]:
        if not isinstance(name, str) or not name.strip() or len(name) > 32:
            raise ArchidektError("contract", f"{what} name must be 1 to 32 characters.")
        if not isinstance(color, str) or not HEX_COLOR_RE.fullmatch(color):
            raise ArchidektError("contract", "color must be a hex color like #fa890d.")
        return {"name": name, "color": color}

    async def create_color_tag(self: ArchidektClient, token: str, name: str, color: str) -> Any:
        body = AccountRequests._tag_body(name, color)
        return await self._request("POST", "/decks/colorTags/", token=token, json_body=body)

    async def update_color_tag(self: ArchidektClient, token: str, tag: dict[str, Any]) -> Any:
        tid = _id(tag.get("id"), "color tag ID")
        body = {**tag, **AccountRequests._tag_body(tag.get("name"), tag.get("color")), "id": tid}
        return await self._request("PATCH", f"/decks/colorTags/{tid}/", token=token, json_body=body)

    async def delete_color_tag(self: ArchidektClient, token: str, tag_id: int) -> None:
        await self._request("DELETE", f"/decks/colorTags/{_id(tag_id, 'color tag ID')}/", token=token)

    @staticmethod
    def _binder_tag_body(name: Any, color: Any) -> dict[str, Any]:
        tag = AccountRequests._tag_body(name, color, "Binder tag")
        return {"tagname": tag["name"], "tagcolor": tag["color"]}

    async def create_collection_tag(self: ArchidektClient, token: str, name: str, color: str) -> Any:
        body = AccountRequests._binder_tag_body(name, color)
        return await self._request("POST", "/collection/tags/", token=token, json_body=body)

    async def update_collection_tag(self: ArchidektClient, token: str, tag: dict[str, Any]) -> Any:
        tid = _id(tag.get("id"), "collection tag ID")
        body = AccountRequests._binder_tag_body(tag.get("name"), tag.get("color"))
        return await self._request("PATCH", f"/collection/modifyTag/{tid}/", token=token, json_body=body)

    async def delete_collection_tag(self: ArchidektClient, token: str, tag_id: int) -> None:
        await self._request(
            "DELETE", f"/collection/modifyTag/{_id(tag_id, 'collection tag ID')}/", token=token
        )

    async def clear_collection(self: ArchidektClient, token: str) -> None:
        await self._request("DELETE", "/collection/clear/", token=token)

    async def pins(self: ArchidektClient, token: str) -> list[dict[str, Any]]:
        return _rows(await self._request("GET", "/users/pins/", token=token, fresh=True), "cards")

    async def pin_cards(self: ArchidektClient, token: str, cards: list[dict[str, Any]]) -> Any:
        body = []
        for c in cards:
            qty = c.get("quantity")
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                raise ArchidektError("contract", "Pin quantity must be 1 or more.")
            body.append(
                {
                    "cardId": _id(c.get("cardId"), "card ID"),
                    "notes": str(c.get("notes") or ""),
                    "modifier": str(c.get("modifier") or "Normal"),
                    "quantity": qty,
                }
            )
        if not body:
            raise ArchidektError("contract", "No cards to pin.")
        return await self._request("POST", "/users/pins/", token=token, json_body={"cards": body})

    async def update_pin(
        self: ArchidektClient,
        token: str,
        pin_id: int,
        *,
        card_id: int,
        quantity: int,
        notes: str,
        modifier: str,
    ) -> Any:
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise ArchidektError("contract", "Pin quantity must be 1 or more (remove the pin instead).")
        body = {
            "card": _id(card_id, "card ID"),
            "quantity": quantity,
            "notes": str(notes),
            "modifier": modifier,
        }
        return await self._request(
            "PATCH", f"/users/pins/{_id(pin_id, 'pin ID')}/", token=token, json_body=body
        )

    async def delete_pin(self: ArchidektClient, token: str, pin_id: int) -> None:
        await self._request("DELETE", f"/users/pins/{_id(pin_id, 'pin ID')}/", token=token)

    async def delete_all_pins(self: ArchidektClient, token: str) -> None:
        await self._request("DELETE", "/users/pins/deleteAll/", token=token)

    async def custom_cards(
        self: ArchidektClient, token: str, search: str = "", page: int = 1
    ) -> dict[str, Any]:
        params = {
            "search": search,
            "orderBy": "name",
            "orderDirection": "ascending",
            "page": max(1, int(page)),
        }
        body = await self._request("GET", "/decks/customCards/", token=token, params=params, fresh=True)
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise ArchidektError("contract", "Unexpected custom card list shape.")
        return body

    @staticmethod
    def _custom_body(card: dict[str, Any], owner: int) -> dict[str, Any]:
        body: dict[str, Any] = {k: card.get(k) for k in CUSTOM_CARD_FIELDS}
        for k, v in list(body.items()):
            if isinstance(v, str) and not v.strip():
                body[k] = None
        if not body.get("frontName"):
            raise ArchidektError("contract", "Custom cards need a front name.")
        if not any(body.get(k) for k in ("frontTypes", "frontSubTypes", "frontSuperTypes")):
            raise ArchidektError("contract", "Custom cards need at least one type.")
        body["hasBack"] = bool(body.get("hasBack"))
        if not body["hasBack"]:
            for k in CUSTOM_CARD_FIELDS:
                if k.startswith("back"):
                    body[k] = None
        cmc = body.get("cmc")
        body["cmc"] = cmc if isinstance(cmc, (int, float)) and not isinstance(cmc, bool) and cmc >= 0 else 0
        body["owner"] = _id(owner, "user ID")
        return body

    async def create_custom_card(self: ArchidektClient, token: str, card: dict[str, Any], owner: int) -> Any:
        body = {**AccountRequests._custom_body(card, owner), "id": None}
        resp = await self._request(
            "POST", "/decks/customCards/", token=token, json_body={"customCards": [body]}
        )
        if isinstance(resp, dict) and isinstance(resp.get("customCards"), list) and resp["customCards"]:
            return resp["customCards"][0]
        return resp

    async def update_custom_card(
        self: ArchidektClient, token: str, card_id: int, card: dict[str, Any], owner: int
    ) -> Any:
        cid = _id(card_id, "custom card ID")
        body = {**AccountRequests._custom_body(card, owner), "id": cid}
        return await self._request("PATCH", f"/decks/customCards/{cid}/", token=token, json_body=body)

    async def delete_custom_card(self: ArchidektClient, token: str, card_id: int) -> None:
        await self._request("DELETE", f"/decks/customCards/{_id(card_id, 'custom card ID')}/", token=token)

    async def upload_image(self: ArchidektClient, token: str, png: bytes) -> str:
        resp = await self._request("PUT", "/users/uploadImage/", token=token, upload=(png, "tmp.png"))
        url = resp.get("imageUrl") if isinstance(resp, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ArchidektError("contract", "Archidekt's answer to the upload had no picture address.")
        return url

    async def create_package(self: ArchidektClient, token: str, fields: dict[str, Any]) -> dict[str, Any]:
        name = fields.get("name")
        pkg = fields.get("cardPackage") or {}
        if not isinstance(name, str) or not name.strip():
            raise ArchidektError("contract", "Package name is empty.")
        if not isinstance(pkg.get("keywords"), str) or not pkg["keywords"].strip():
            raise ArchidektError("contract", "Package keywords are required.")
        budget = pkg.get("budget")
        if budget is not None and budget not in (1, 2, 3, 4):
            raise ArchidektError("contract", "budget must be 1 to 4 or none.")
        formats = pkg.get("intendedFormats") or []
        if any(isinstance(f, bool) or not isinstance(f, int) for f in formats):
            raise ArchidektError("contract", "Intended formats must be format IDs.")
        body: dict[str, Any] = {
            "name": name,
            "deckFormat": None,
            "description": "",
            "featured": "",
            "playmat": "",
            "private": bool(fields.get("private")),
            "cardPackage": {"keywords": pkg["keywords"], "budget": budget, "intendedFormats": list(formats)},
        }
        if fields.get("parent_folder") is not None:
            body["parent_folder"] = _id(fields["parent_folder"], "folder ID")
        resp = await self._request("POST", "/decks/packages/", token=token, json_body=body)
        if not isinstance(resp, dict) or not is_digits(str(resp.get("id") or "")):
            raise ArchidektError("contract", "Archidekt's answer had no ID for the new package.")
        return resp

    async def update_package(
        self: ArchidektClient, token: str, package_id: int, block: dict[str, Any]
    ) -> Any:
        pid = _id(package_id, "package ID")
        return await self._request("PATCH", f"/decks/packages/{pid}/", token=token, json_body=block)

    async def packages_list(
        self: ArchidektClient,
        token: str,
        *,
        owner: str | None = None,
        bookmarks: bool = False,
        name: str = "",
        intended_format: int | None = None,
        budget: int | None = None,
        page: int = 1,
    ) -> dict[str, Any]:
        params = {
            "name": name,
            "orderBy": "-importCount",
            "intendedFormat": "" if intended_format is None else str(int(intended_format)),
            "budget": "" if budget is None else str(int(budget)),
            "packages": "true",
            "ascending": "false",
            "page": str(int(page)),
        }
        if owner is not None:
            params["ownerUsername"] = owner
        if bookmarks:
            params["bookmarks"] = "true"
        body = await self._request("GET", SEARCH_PATH, token=token, params=params, fresh=True)
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise ArchidektError("contract", "Unexpected package list shape.")
        return body

    async def package_cards(self: ArchidektClient, token: str, package_deck_id: str) -> dict[str, Any]:
        did = _deck(package_deck_id)
        body = await self._request(
            "GET", f"/decks/{did}/", token=token, params={"incrementPackageImport": "true"}, fresh=True
        )
        if not isinstance(body, dict) or not isinstance(body.get("cards"), list):
            raise ArchidektError("contract", "Unexpected package shape.")
        return body

    async def create_deck_help(
        self: ArchidektClient, token: str, deck_id: str, goals: str, issues: str
    ) -> Any:
        body = {"active": True, "goals": rich_doc(goals), "issues": rich_doc(issues)}
        return await self._request("POST", f"/decks/{_deck(deck_id)}/help/", token=token, json_body=body)

    async def update_deck_help(
        self: ArchidektClient, token: str, help_id: int, goals: str, issues: str, *, active: bool
    ) -> Any:
        body = {"active": bool(active), "goals": rich_doc(goals), "issues": rich_doc(issues)}
        return await self._request(
            "PATCH", f"/decks/help/{_id(help_id, 'help request ID')}/", token=token, json_body=body
        )

    async def report(self: ArchidektClient, token: str, url: str, kind: str, message: str) -> Any:
        if kind not in REPORT_TYPES:
            raise ArchidektError("contract", "Unknown report kind.")
        if not url.startswith("https://archidekt.com/"):
            raise ArchidektError("contract", "A report names a page on archidekt.com.")
        if not message.strip():
            raise ArchidektError("contract", "A report needs a message.")
        body = {"url": url, "type": kind, "message": message}
        return await self._request("POST", "/users/moderator/report/", token=token, json_body=body)

    async def registration_pdf(self: ArchidektClient, token: str, fields: dict[str, Any]) -> str:
        resp = await self._request("POST", "/decks/exportPdf/", token=token, json_body=fields)
        url = resp.get("fileUrl") if isinstance(resp, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ArchidektError("contract", "Archidekt's answer had no address for the PDF.")
        return url

    async def user_private(self: ArchidektClient, token: str, user_id: int) -> dict[str, Any]:
        uid = _id(user_id, "user ID")
        body = await self._request("GET", f"/users/{uid}/private/", token=token, fresh=True)
        if not isinstance(body, dict):
            raise ArchidektError("contract", "Unexpected profile shape.")
        return body

    async def patch_user_private(
        self: ArchidektClient,
        token: str,
        user_id: int,
        *,
        profile: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        username: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if profile:
            bad = set(profile) - set(PROFILE_KEYS) - set(COLLECTION_KEYS)
            if bad:
                raise ArchidektError("contract", f"Unknown profile keys: {sorted(bad)}.")
            body["profile"] = dict(profile)
        if settings:
            bad = set(settings) - set(ACCOUNT_SETTING_KEYS)
            if bad:
                raise ArchidektError("contract", f"Unknown account setting keys: {sorted(bad)}.")
            body["accountSettings"] = dict(settings)
        if username is not None:
            if not username.strip():
                raise ArchidektError("contract", "username is empty.")
            body["username"] = username
        if not body:
            raise ArchidektError("contract", "Nothing to change.")
        uid = _id(user_id, "user ID")
        resp = await self._request("PATCH", f"/users/{uid}/private/", token=token, json_body=body)
        return resp if isinstance(resp, dict) else {}

    async def upload_avatar(
        self: ArchidektClient, token: str, user_id: int, picture: bytes, name: str
    ) -> Any:
        uid = _id(user_id, "user ID")
        return await self._request("PUT", f"/users/uploadAvatar/{uid}/", token=token, upload=(picture, name))

    async def notification_count(self: ArchidektClient, token: str, user_id: int) -> int:
        uid = _id(user_id, "user ID")
        body = await self._request("GET", f"/users/{uid}/notificationCount/", token=token, fresh=True)
        n = body.get("notificationCount") if isinstance(body, dict) else None
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ArchidektError("contract", "Unexpected notification count shape.")
        return n

    async def notifications(self: ArchidektClient, token: str, user_id: int) -> list[dict[str, Any]]:
        uid = _id(user_id, "user ID")
        body = await self._request("GET", f"/users/{uid}/notifications/", token=token, fresh=True)
        return _rows(body, "notifications")

    async def contest_entries(
        self: ArchidektClient, token: str | None, thread_id: int
    ) -> list[dict[str, Any]]:
        tid = _id(thread_id, "thread ID")
        body = await self._request(
            "GET", f"/comments/contestSubmission/decks/{tid}/", token=token, fresh=True
        )
        return _rows(body, "results")

    async def contest_submit(
        self: ArchidektClient, token: str, owner: int, thread_id: int, deck_id: str
    ) -> Any:
        body = {
            "owner": _id(owner, "user ID"),
            "parentPost": _id(thread_id, "thread ID"),
            "deck": int(_deck(deck_id)),
        }
        return await self._request("POST", "/comments/contestSubmission/", token=token, json_body=body)

    async def contest_withdraw(self: ArchidektClient, token: str, submission_id: int) -> None:
        sid = _id(submission_id, "entry ID")
        await self._request("DELETE", f"/comments/contestSubmission/delete/{sid}/", token=token)
