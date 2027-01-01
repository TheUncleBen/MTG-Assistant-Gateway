from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from .busy import outage

logger = logging.getLogger(__name__)

INTERVAL = 3600.0
MAX_BACKOFF = 6 * 3600.0
FIRST_DELAY = 120.0
TIMEOUT = 20.0
MAX_GROUPS_PAGE = 20
MAX_REMOVALS_ANYWAY = 3
MAX_REMOVED_SHARE = 0.25


class SweepRefused(Exception): ...


@dataclass(frozen=True)
class Plan:
    remove: list[str]
    allowed: int
    linked: int


def members(body: Any, name: str) -> list[dict[str, Any]]:
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise SweepRefused("Unexpected answer shape from Authentik.")
    pagination = body.get("pagination")
    if isinstance(pagination, dict) and int(pagination.get("total_pages") or 1) > 1:
        raise SweepRefused("Authentik's answer was split into pages.")
    found = [g for g in body["results"] if isinstance(g, dict) and g.get("name") == name]
    if len(found) != 1:
        raise SweepRefused(
            f"Group “{name}” found {len(found)} times (is the name right, and may the token view that group?)"
        )
    users = found[0].get("users_obj")
    if not isinstance(users, list):
        raise SweepRefused(f"Group “{name}” came without its members (users_obj).")
    out = []
    for u in users:
        if not isinstance(u, dict) or not isinstance(u.get("uid"), str) or not u["uid"]:
            raise SweepRefused(f"A member of “{name}” has no uid.")
        if not isinstance(u.get("is_active"), bool):
            raise SweepRefused(f"A member of “{name}” has no is_active.")
        out.append({"uid": u["uid"], "is_active": u["is_active"]})
    return out


def plan(groups: dict[str, list[dict[str, Any]]], linked: list[str], known: list[str]) -> Plan:
    allowed = {m["uid"] for ms in groups.values() for m in ms if m["is_active"]}
    if not allowed:
        raise SweepRefused("Authentik says nobody is in the groups; not trusting an empty answer.")
    if not allowed.intersection(known):
        raise SweepRefused(
            "Nobody the gateway knows is among the members Authentik lists: check that the "
            "provider's subject mode is 'Based on the User's hashed ID' and the group names."
        )
    remove = sorted(sub for sub in linked if sub not in allowed)
    if len(remove) > MAX_REMOVALS_ANYWAY and len(remove) > MAX_REMOVED_SHARE * len(linked):
        raise SweepRefused(
            f"It would delete {len(remove)} of {len(linked)} stored Archidekt sessions at once; "
            "check the provider's subject mode and the group names, and use Disable on the admin "
            "page for people you removed."
        )
    return Plan(remove=remove, allowed=len(allowed), linked=len(linked))


SETUP = "docs/IDP-AUTHENTIK.md, section “Optional: removed-member clean-up”"
NEXT_STEPS = (
    (
        outage("unreachable", "Authentik").removesuffix("."),
        "Check that the gateway can reach Authentik at the issuer's address "
        "(MTG_OIDC_ISSUER). It tries again by itself.",
    ),
    (
        "Authentik answered HTTP 401",
        f"The token was refused: it expired or was deleted. Make a new "
        f"token and Docker secret ({SETUP}, steps 5 to 7).",
    ),
    (
        "Authentik answered HTTP 403",
        f"The token was refused: it expired, was deleted, or its service "
        f"account was deactivated. Make a new token and Docker secret ({SETUP}, steps 5 to 7).",
    ),
    (
        "Authentik answered HTTP",
        "Authentik had a problem or sent the request elsewhere. It tries again "
        "by itself; if this stays, check that MTG_OIDC_ISSUER is Authentik's own address.",
    ),
    (
        " found ",
        f"Check that MTG_REQUIRED_GROUP and MTG_ADMIN_GROUP match the Authentik group names "
        f"exactly, and that the role has Can view Group on each of them ({SETUP}, step 4).",
    ),
    (
        "Authentik says nobody is in the groups",
        f"Check that the groups have members and that the role "
        f"has Can view Group on each of them ({SETUP}, step 4).",
    ),
    (
        "nobody the gateway knows",
        "In Authentik, set the gateway provider's Subject mode to Based on "
        "the User's hashed ID, and check the group names.",
    ),
    (
        "it would delete",
        "If you removed those people on purpose, press Disable for each of them on the "
        "Users page; otherwise check the provider's Subject mode and the group names.",
    ),
)
NEXT_STEP_OTHER = "Check that MTG_OIDC_ISSUER is Authentik's own address, then see the gateway's log."


def next_step(error: str) -> str:
    for phrase, step in NEXT_STEPS:
        if phrase in error:
            return step
    if error == "unexpected error":
        return "See the gateway's log for the error. It tries again by itself."
    return NEXT_STEP_OTHER


class AuthentikSweep:
    def __init__(self, settings: Any, db: Any, decks: Any, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.db = db
        self.decks = decks
        self.api = settings.authentik_api_url
        self._token = settings.authentik_api_token
        self._http = http
        self.groups = [g for g in (settings.required_group, settings.admin_group) if g]
        self.last: dict[str, Any] = {"ok": None, "at": None, "removed": 0, "allowed": 0, "error": None}

    @property
    def enabled(self) -> bool:
        return bool(self._token and self.api and self.settings.required_group)

    def why_off(self) -> str | None:
        if self.enabled:
            return None
        if self.settings.authentik_api_token_problem:
            return (
                "removed-member clean-up is off: the Authentik API token can't be read "
                f"({self.settings.authentik_api_token_problem}); it is optional (docs/IDP-AUTHENTIK.md)"
            )
        if self._token and not self.settings.required_group:
            return "removed-member clean-up is off: it needs MTG_REQUIRED_GROUP"
        return None

    def status(self) -> dict[str, Any]:
        if not self.enabled:
            reason = self.why_off() or (
                "removed-member clean-up is off: no Authentik API token "
                "(the mtg_authentik_api_token secret); it is optional (docs/IDP-AUTHENTIK.md)"
            )
            if self.settings.authentik_api_token_problem:
                cause = "token-unreadable"
            elif self._token and not self.settings.required_group:
                cause = "no-group"
            else:
                cause = "no-token"
            off: dict[str, Any] = {"state": "off", "cause": cause, "reason": reason}
            if cause == "token-unreadable" and self.settings.authentik_api_token_missing:
                off["missing"] = True
            return off
        if self.last["ok"] is None:
            return {"state": "waiting", "first_after_seconds": int(FIRST_DELAY)}
        if self.last["ok"]:
            return {
                "state": "ok",
                "at": self.last["at"],
                "removed": self.last["removed"],
                "allowed": self.last["allowed"],
            }
        return {"state": "failed", "at": self.last["at"], "error": self.last["error"]}

    async def _group(self, http: httpx.AsyncClient, name: str) -> list[dict[str, Any]]:
        try:
            r = await http.get(
                f"{self.api}/api/v3/core/groups/",
                params={
                    "name": name,
                    "include_users": "true",
                    "include_children": "false",
                    "include_parents": "false",
                    "include_inherited_roles": "false",
                    "page_size": str(MAX_GROUPS_PAGE),
                },
                headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise SweepRefused(
                f"{outage('unreachable', 'Authentik').removesuffix('.')} ({type(exc).__name__})."
            ) from exc
        if r.status_code != 200:
            raise SweepRefused(f"Authentik answered HTTP {r.status_code}.")
        try:
            body = r.json()
        except ValueError as exc:
            raise SweepRefused("Authentik's answer was not JSON.") from exc
        return members(body, name)

    async def run_once(self) -> Plan:
        http = self._http or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            answers = {name: await self._group(http, name) for name in self.groups}
        finally:
            if self._http is None:
                await http.aclose()
        links = await asyncio.to_thread(self.db.active_links)
        known = await asyncio.to_thread(self.db.all_user_subs)
        p = plan(answers, [row["sub"] for row in links], known)
        by_sub = {row["sub"]: row["secret_enc"] for row in links}
        removed: list[str] = []
        for sub in p.remove:
            if await asyncio.to_thread(self.db.revoke_link, sub, only_secret=by_sub[sub]):
                await asyncio.to_thread(
                    self.db.audit,
                    "archidekt_link_swept",
                    sub=sub,
                    detail={"reason": "not in the required or admin group at the identity provider"},
                )
                removed.append(sub)
        if removed:
            logger.info("removed-member clean-up deleted %d stored Archidekt session(s)", len(removed))
        logger.info("removed-member clean-up ran: %d allowed member(s), %d removed", p.allowed, len(removed))
        return Plan(remove=removed, allowed=p.allowed, linked=p.linked)

    async def loop(self) -> None:
        delay = FIRST_DELAY
        failures = 0
        while True:
            await asyncio.sleep(delay)
            try:
                p = await self.run_once()
                self.last.update(
                    ok=True, at=int(time.time()), removed=len(p.remove), allowed=p.allowed, error=None
                )
                failures, delay = 0, INTERVAL
            except SweepRefused as exc:
                failures += 1
                delay = min(INTERVAL * (2 ** (failures - 1)), MAX_BACKOFF)
                self.last.update(ok=False, at=int(time.time()), error=str(exc))
                logger.warning("removed-member clean-up skipped, nothing deleted: %s", exc)
            except Exception:
                failures += 1
                delay = min(INTERVAL * (2 ** (failures - 1)), MAX_BACKOFF)
                self.last.update(ok=False, at=int(time.time()), error="unexpected error")
                logger.exception("removed-member clean-up failed, nothing more deleted this round")
