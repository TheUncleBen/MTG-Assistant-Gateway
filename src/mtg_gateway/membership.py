from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from collections.abc import Awaitable, Callable
from enum import Enum
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .avatars import AvatarStore
from .db import SESSION_HOLDER, hash_token
from .oidc import IdPTokens, IdPUnavailable, groups_claim_present, resolve_groups
from .timing import add_time, idp_time

logger = logging.getLogger(__name__)

EXPIRY_MARGIN = 30
RENEW_LEAD = 10
RENEW_WINDOW = 15 * 60
KEEP_ALIVE = 86400
MAX_CACHED = 10_000
STORED_YES_MAX_AGE = 86400
ASSISTANT_HOLDER = "ai:"
LOGIN_HOLDER = "login:"


SIGN_IN_AGAIN = "Sign in again at {url}, then try again. Your connected assistants stay connected."


def session_holder(session_id: str) -> str:
    return SESSION_HOLDER + hash_token(session_id)


def assistant_holder(sub: str) -> str:
    return ASSISTANT_HOLDER + sub


def login_holder(login_id: str) -> str:
    return LOGIN_HOLDER + hash_token(login_id)


class Membership(Enum):
    ALLOWED = "allowed"
    REVOKED = "revoked"
    SIGN_IN = "sign_in"
    UNAVAILABLE = "unavailable"


class MembershipChecker:
    def __init__(self, settings: Any, db: Any, oidc: Any):
        self.settings = settings
        self.db = db
        self.oidc = oidc
        self.fernet = Fernet(settings.fernet_key.encode())
        self._checked: dict[str, float] = {}
        self._owners: dict[str, str] = {}
        self._unreachable: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._renewals: dict[str, asyncio.Task[None]] = {}
        self._refreshing: set[str] = set()
        self._background: dict[str, asyncio.Task[Membership]] = {}
        self._warned_no_refresh = False
        self.avatars = AvatarStore(settings.data_dir / "avatars")

    def store(self, holder: str, sub: str, tokens: IdPTokens) -> None:
        if not tokens.refresh_token and not self._warned_no_refresh:
            self._warned_no_refresh = True
            logger.warning(
                "the identity provider issued no refresh token (offline_access not in MTG_OIDC_SCOPES "
                "or not allowed for the client): members must sign in again whenever its access "
                "token runs out (docs/IDP-AUTHENTIK.md, docs/IDP-OTHERS.md)"
            )
        self.db.save_idp_grant(
            holder,
            sub,
            refresh_enc=self._seal(tokens.refresh_token),
            access_enc=self._seal(tokens.access_token),
            access_expires_at=int(tokens.access_expires_at or 0),
            signed_in=True,
        )
        self._remember(holder, sub, time.monotonic())

    def adopt(self, old: str, new: str) -> bool:
        if not self.db.move_idp_grant(old, new):
            return False
        sub, asked = self._owners.pop(old, None), self._checked.pop(old, None)
        stale = self._renewals.pop(new, None)
        if stale is not None:
            stale.cancel()
        if sub is not None and asked is not None:
            self._remember(new, sub, asked)
        else:
            self._checked.pop(new, None)
        return True

    def forget(self, sub: str) -> None:
        for holder in [h for h, owner in self._owners.items() if owner == sub]:
            self._checked.pop(holder, None)
            self._owners.pop(holder, None)

    def _remember(self, holder: str, sub: str, asked: float) -> None:
        if len(self._checked) >= MAX_CACHED and holder not in self._checked:
            self._checked.clear()
            self._owners.clear()
        self._checked[holder] = asked
        self._owners[holder] = sub
        self._unreachable.pop(holder, None)

    def _seal(self, value: str | None) -> str:
        return self.fernet.encrypt(value.encode()).decode() if value else ""

    def _open(self, value: str) -> str | None:
        if not value:
            return None
        try:
            return self.fernet.decrypt(value.encode()).decode()
        except InvalidToken:
            return None

    async def check(self, sub: str, holder: str | None = None, *, page: bool = False) -> Membership:
        started = time.perf_counter()
        try:
            return await self._check(sub, holder, page)
        finally:
            add_time(idp_time, time.perf_counter() - started)

    async def _check(self, sub: str, holder: str | None, page: bool) -> Membership:
        if holder is None:
            return await self._check_member(sub, page)
        if holder not in self._checked and self.db.get_idp_grant(holder) is None:
            outcome = await self._check_member(sub, page)
            if outcome is Membership.SIGN_IN:
                return self._sign_in_again(sub, holder, "no_idp_grant")
            return outcome
        how = self._fresh(sub, holder, page)
        if how == "fresh":
            return Membership.ALLOWED
        if how == "background" and self._check_in_background(holder, sub, holder):
            return Membership.ALLOWED
        return await self._check_now(sub, holder)

    def _fresh(self, sub: str, holder: str, page: bool) -> str | None:
        ttl = self.settings.membership_check_ttl
        if not ttl or holder in self._unreachable:
            return None
        last = self._checked.get(holder)
        if last is None:
            if not page:
                return None
            grant = self.db.get_idp_grant(holder)
            if grant is None or grant.get("sub") != sub or not grant.get("checked_at"):
                return None
            if time.time() - int(grant["checked_at"]) >= STORED_YES_MAX_AGE:
                return None
            return "background"
        if time.monotonic() - last < ttl:
            return "fresh"
        return "background" if page else None

    async def _check_member(self, sub: str, page: bool) -> Membership:
        holders = [g["holder"] for g in self.db.idp_grants_for(sub)]
        ways = [self._fresh(sub, h, page) for h in holders]
        if "fresh" in ways:
            return Membership.ALLOWED
        if "background" in ways and self._check_in_background("member:" + sub, sub, None):
            return Membership.ALLOWED
        return await self._check_member_now(sub, holders)

    async def _check_member_now(self, sub: str, holders: list[str] | None = None) -> Membership:
        if holders is None:
            holders = [g["holder"] for g in self.db.idp_grants_for(sub)]
        if not holders:
            user = self.db.get_user(sub)
            if user is None or user.get("disabled_at"):
                return Membership.REVOKED
            return Membership.SIGN_IN
        for holder in holders:
            outcome = await self._check_now(sub, holder)
            if outcome is not Membership.SIGN_IN:
                return outcome
        return Membership.SIGN_IN

    def _check_in_background(self, key: str, sub: str, holder: str | None) -> bool:
        running = self._background.get(key)
        if running is not None and not running.done():
            return True
        if len(self._background) >= MAX_CACHED:
            return False
        work = self._check_now(sub, holder) if holder is not None else self._check_member_now(sub)
        task = asyncio.get_running_loop().create_task(work, context=contextvars.Context())
        self._background[key] = task

        def done(t: asyncio.Task[Membership]) -> None:
            if self._background.get(key) is t:
                self._background.pop(key, None)
            if not t.cancelled() and t.exception() is not None:
                logger.warning("background membership check failed: %r", t.exception())

        task.add_done_callback(done)
        return True

    async def _check_now(self, sub: str, holder: str) -> Membership:
        ttl = self.settings.membership_check_ttl
        lock = self._locks.setdefault(holder, asyncio.Lock())
        async with lock:
            last = self._checked.get(holder)
            if ttl and last is not None and time.monotonic() - last < ttl:
                return Membership.ALLOWED
            asked = time.monotonic()
            outcome = await self._ask(sub, holder)
            if outcome is Membership.ALLOWED:
                self._remember(holder, sub, asked)
                self.db.mark_idp_grant_checked(holder)
                self._plan_renewal(sub, holder)
                self._keep_alive(sub, holder)
            else:
                self._checked.pop(holder, None)
                self._owners.pop(holder, None)
                if outcome is Membership.UNAVAILABLE:
                    while len(self._unreachable) >= MAX_CACHED:
                        del self._unreachable[next(iter(self._unreachable))]
                    self._unreachable[holder] = asked
                else:
                    self._unreachable.pop(holder, None)
                if outcome is Membership.REVOKED:
                    self.forget(sub)
        if len(self._locks) > MAX_CACHED:
            for key in [k for k, v in self._locks.items() if not v.locked()]:
                del self._locks[key]
        return outcome

    async def _ask(self, sub: str, holder: str) -> Membership:
        user = self.db.get_user(sub)
        if user is None or user.get("disabled_at"):
            return Membership.REVOKED
        grant = self.db.get_idp_grant(holder)
        if grant is None or grant.get("sub") != sub:
            return self._sign_in_again(sub, holder, "no_idp_grant")
        access = self._open(grant["access_enc"])
        refresh = self._open(grant["refresh_enc"])
        expires_at = int(grant["access_expires_at"] or 0)
        claim = self.settings.oidc_groups_claim
        info: dict[str, Any] | None = None
        id_claims: dict[str, Any] | None = None
        refreshed = False
        current = access
        try:
            if access and (not refresh or not expires_at or expires_at - EXPIRY_MARGIN > time.time()):
                info = await self.oidc.userinfo(access)
            if info is None:
                if not refresh:
                    return self._sign_in_again(sub, holder, "no_idp_refresh_token")
                tokens = await self._renew(holder, sub, refresh)
                if tokens is None:
                    return self._sign_in_again(sub, holder, "idp_refused_refresh")
                id_claims, refreshed, current = tokens.id_claims, True, tokens.access_token
                info = await self.oidc.userinfo(tokens.access_token or "")
                if info is None:
                    return self._sign_in_again(sub, holder, "idp_refused_userinfo")
            if not groups_claim_present(info, claim) and not refreshed and refresh:
                refresh = self._open((self.db.get_idp_grant(holder) or {}).get("refresh_enc", "")) or refresh
                tokens = await self._renew(holder, sub, refresh)
                if tokens is None:
                    return self._sign_in_again(sub, holder, "idp_refused_refresh")
                id_claims, current = tokens.id_claims, tokens.access_token or current
        except IdPUnavailable as exc:
            logger.warning("membership check could not reach the identity provider: %s", exc)
            return Membership.UNAVAILABLE
        if str(info.get("sub")) != sub or (id_claims is not None and str(id_claims.get("sub")) != sub):
            return self._revoke(sub, "idp_subject_mismatch", None)
        if groups_claim_present(info, claim):
            source: dict[str, Any] = info
        elif id_claims is not None and groups_claim_present(id_claims, claim):
            source = id_claims
        elif not self.settings.required_group:
            if user.get("groups"):
                self.db.set_user_groups(sub, [])
                self.db.audit("groups_changed", sub=sub, detail={"groups": []})
            return Membership.ALLOWED
        else:
            logger.warning(
                "membership check found no %r claim in userinfo or a refreshed ID token; "
                "the member must sign in again (see docs/IDP-OTHERS.md)",
                claim,
            )
            return self._sign_in_again(sub, holder, "no_groups_claim")
        groups = resolve_groups(source, claim)
        if not self.settings.grants_access(groups):
            return self._revoke(sub, "not_in_group", groups)
        if groups != user.get("groups"):
            self.db.set_user_groups(sub, groups)
            self.db.audit("groups_changed", sub=sub, detail={"groups": groups[:50]})
        if self.db.get_user(sub) is None:
            return Membership.REVOKED
        await self.avatars.update(sub, info, self.picture_fetcher(current))
        return Membership.ALLOWED

    def _plan_renewal(self, sub: str, holder: str) -> None:
        grant = self.db.get_idp_grant(holder) or {}
        expires_at = int(grant.get("access_expires_at") or 0)
        if not expires_at or not grant.get("refresh_enc"):
            return
        delay = expires_at - EXPIRY_MARGIN - RENEW_LEAD - time.time()
        if delay <= 0 or delay > RENEW_WINDOW:
            return
        self._start_renewal(sub, holder, delay, keep_alive=False)

    def _keep_alive(self, sub: str, active: str) -> None:
        cutoff = time.time() - KEEP_ALIVE
        for grant in self.db.idp_grants_for(sub):
            holder = grant["holder"]
            if holder == active or not grant.get("refresh_enc") or int(grant["updated_at"]) > cutoff:
                continue
            running = self._renewals.get(holder)
            if running is not None and not running.done():
                continue
            self._start_renewal(sub, holder, 0.0, keep_alive=True)

    def _start_renewal(self, sub: str, holder: str, delay: float, *, keep_alive: bool) -> None:
        old = self._renewals.pop(holder, None)
        if old is not None and old is not asyncio.current_task():
            old.cancel()
        if len(self._renewals) >= MAX_CACHED:
            return
        task = asyncio.create_task(self._renew_later(sub, holder, delay, keep_alive=keep_alive))
        self._renewals[holder] = task
        task.add_done_callback(lambda t: self._renewals.get(holder) is t and self._renewals.pop(holder, None))

    async def _renew_later(self, sub: str, holder: str, delay: float, *, keep_alive: bool = False) -> None:
        await asyncio.sleep(delay)
        lock = self._locks.setdefault(holder, asyncio.Lock())
        async with lock:
            user = self.db.get_user(sub)
            grant = self.db.get_idp_grant(holder) or {}
            if user is None or user.get("disabled_at") or grant.get("sub") != sub:
                return
            if keep_alive:
                if int(grant.get("updated_at") or 0) > time.time() - KEEP_ALIVE:
                    return
            else:
                expires_at = int(grant.get("access_expires_at") or 0)
                if not expires_at or expires_at - EXPIRY_MARGIN - time.time() > RENEW_LEAD + 1:
                    return
            old = grant.get("refresh_enc") or ""
            refresh = self._open(old)
            if not refresh:
                return
            self._refreshing.add(holder)
            try:
                tokens = await self.oidc.refresh(refresh)
            except IdPUnavailable as exc:
                logger.info("renewing the provider token in the background failed: %s", exc)
                return
            finally:
                self._refreshing.discard(holder)
            if tokens is not None:
                self.db.replace_idp_grant(
                    holder,
                    old_refresh_enc=old,
                    refresh_enc=self._seal(tokens.refresh_token),
                    access_enc=self._seal(tokens.access_token),
                    access_expires_at=int(tokens.access_expires_at or 0),
                )

    async def aclose(self, grace: float = 5.0) -> None:
        for check in list(self._background.values()):
            check.cancel()
        await asyncio.gather(*self._background.values(), return_exceptions=True)
        self._background.clear()
        tasks = dict(self._renewals)
        self._renewals.clear()
        busy = [t for holder, t in tasks.items() if holder in self._refreshing]
        for t in tasks.values():
            if t not in busy:
                t.cancel()
        if busy:
            await asyncio.wait(busy, timeout=grace)
        for t in tasks.values():
            t.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)

    def picture_fetcher(self, access: str | None) -> Callable[[], Awaitable[str | None]] | None:
        if not access:
            return None
        return lambda: self.oidc.uploaded_picture(access)

    async def _renew(self, holder: str, sub: str, refresh: str) -> IdPTokens | None:
        tokens = await self.oidc.refresh(refresh)
        if tokens is not None:
            self.db.save_idp_grant(
                holder,
                sub,
                refresh_enc=self._seal(tokens.refresh_token),
                access_enc=self._seal(tokens.access_token),
                access_expires_at=int(tokens.access_expires_at or 0),
                only_member=True,
            )
        return tokens

    def _sign_in_again(self, sub: str, holder: str, reason: str) -> Membership:
        self.db.delete_idp_grant(holder)
        website = holder.startswith(SESSION_HOLDER)
        ended = website and self.db.end_browser_session(holder[len(SESSION_HOLDER) :], "idp")
        self._checked.pop(holder, None)
        self._owners.pop(holder, None)
        self.db.audit(
            "membership_unverifiable",
            sub=sub,
            detail={
                "reason": reason,
                "sign_in": "website" if website else "assistant",
                "signed_out": int(ended),
            },
        )
        logger.warning(
            "membership check: the identity provider no longer honours one of a member's %s sign-ins "
            "(%s); that sign-in ends and they sign in again. Their other sign-ins and AI apps are kept",
            "website" if website else "AI-app",
            reason,
        )
        return Membership.SIGN_IN

    def _revoke(self, sub: str, reason: str, groups: list[str] | None) -> Membership:
        if groups is None:
            user = self.db.get_user(sub) or {}
            groups = [g for g in user.get("groups") or [] if g not in self._privileged()]
        n = self.db.drop_member(sub, groups)
        self.db.audit("membership_revoked", sub=sub, detail={"reason": reason, "revoked": n})
        logger.info("membership check revoked a member's access (%s)", reason)
        return Membership.REVOKED

    def _privileged(self) -> set[str]:
        return {g for g in (self.settings.required_group, self.settings.admin_group) if g}
