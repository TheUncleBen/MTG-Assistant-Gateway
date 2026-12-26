from __future__ import annotations

import ast
import copy
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

import mtg_gateway
from mtg_gateway import api as api_module
from mtg_gateway import backup_place
from mtg_gateway import decks as decks_mod
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client

from .conftest import AUTO, Stack, stack_with
from .test_account_actions import _contest_ready, _help_ready
from .test_browse_collection import api, linked
from .test_deck_custom_cards import _seed as seed_custom_cards
from .test_decks_and_proxy import linked_user
from .test_folder_move_delete import SUB, _setup

stack_options = stack_with(AUTO.but(scryfall=True))
SRC = Path(mtg_gateway.__file__).parent
WORDS = " ".join(["ramp"] * 12)
NEVER = 10_000


class LateReads:
    def __init__(self, stack: Stack):
        self.inner = stack.ark.transport.handler
        stack.ark.transport.handler = self
        self.held: dict[str, httpx.Response] = {}
        self.owed: dict[str, int] = {}
        self.times = 0
        self.born = 0
        self.late: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            known = set(self.held)
            answer = self.inner(request)
            if self.times and "/rest-auth/" not in request.url.path:
                self.owed = dict.fromkeys(known, self.times)
                self.born = self.times
            return answer
        key = str(request.url)
        if self.owed.get(key):
            self.owed[key] -= 1
            self.late.append(request.url.path)
            old = self.held[key]
            return httpx.Response(old.status_code, content=old.content, headers=old.headers)
        made = request.url.path.split("/")[-2]
        if (
            key not in self.held
            and self.born
            and request.url.path == f"/api/decks/{made}/"
            and made.isdigit()
        ):
            self.born -= 1
            self.late.append(request.url.path)
            return httpx.Response(404, json={"detail": "Not found."})
        answer = self.inner(request)
        self.held[key] = httpx.Response(answer.status_code, content=answer.read(), headers=answer.headers)
        return answer


Go = Callable[[], Awaitable[Any]]


def applied(stack: Stack, made: dict[str, Any]) -> Go:
    async def go() -> dict[str, Any]:
        out = await stack.gw.decks.apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
        assert out["state"] == "applied", out
        return out["result"]

    return go


async def edit(stack: Stack) -> Go:
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
    return applied(stack, await stack.gw.decks.propose(SUB, "42", [change]))


async def restore(stack: Stack) -> Go:
    done = await (await edit(stack))()
    return applied(stack, await stack.gw.decks.propose_restore(SUB, done["snapshot_id"]))


async def details(stack: Stack) -> Go:
    return applied(stack, await stack.gw.decks.propose_deck_details(SUB, "42", {"name": "Another name"}))


def categories(*changes: dict[str, Any]) -> Callable[[Stack], Awaitable[Go]]:
    async def ready(stack: Stack) -> Go:
        flags = {"includedInDeck": True, "includedInPrice": True, "isPremier": False}
        stack.ark.decks[42]["categories"] += [
            {"id": 7000 + n, "name": name, **flags} for n, name in enumerate(("Odd", "Even"))
        ]
        stack.ark.decks[42]["cards"][-1]["categories"] = ["Odd"]
        return applied(stack, await stack.gw.decks.propose_categories(SUB, "42", list(changes)))

    return ready


async def custom_cards(stack: Stack) -> Go:
    seed_custom_cards(stack.ark)
    change = {"action": "add", "custom_card_id": 41, "quantity": 2}
    return applied(stack, await stack.gw.decks.propose_custom_cards(SUB, "42", [change]))


async def clone(stack: Stack) -> Go:
    return applied(stack, await stack.gw.decks.propose_clone(SUB, "42"))


async def new_deck(stack: Stack) -> Go:
    decks = stack.gw.decks
    folder = await decks.create_folder(SUB, "Brews")
    stack.ark.create_honours_folder = False
    cards = [{"name": "Sol Ring", "quantity": 1}]
    made = await decks.propose_new_deck(
        SUB, name="New one", deck_format="commander", cards=cards, folder_id=int(folder["id"])
    )
    return applied(stack, made)


async def new_package(stack: Stack) -> Go:
    made = await stack.gw.decks.propose_new_deck(
        SUB, name="Lands", deck_format="commander", cards=[], package={"keywords": "fetchlands"}
    )
    return applied(stack, made)


async def package_settings(stack: Stack) -> Go:
    made = await (await new_package(stack))()
    wanted = {"package": {"keywords": "fetches"}}
    return applied(stack, await stack.gw.decks.propose_deck_details(SUB, str(made["deck_id"]), wanted))


async def deck_delete(stack: Stack) -> Go:
    return lambda: stack.gw.decks.delete_deck(SUB, "42", stack.ark.decks[42]["name"])


async def cover(stack: Stack) -> Go:
    uid = "11bf83bb-c95b-4b4f-9a56-ce7a1816307a"
    stack.ark.decks[42]["cards"][0]["card"]["uid"] = uid
    return lambda: stack.gw.decks.set_cover(SUB, "42", uid)


def in_folders(work: Callable[[Any, dict[str, int]], Awaitable[Any]]) -> Callable[[Stack], Awaitable[Go]]:
    async def ready(stack: Stack) -> Go:
        ids = _setup(stack)
        stack.ark.next_folder_id = 600
        return lambda: work(stack.gw.decks, ids)

    return ready


async def tag_off(stack: Stack) -> Go:
    made = await stack.gw.decks.add_tag(SUB, "42", "budget")
    return lambda: stack.gw.decks.remove_tag(SUB, "42", int(made["tags"][-1]["id"]))


async def person_off(stack: Stack) -> Go:
    await stack.gw.social.add_collaborator(SUB, "42", 78)
    return lambda: stack.gw.social.remove_collaborator(SUB, "42", 78)


async def comment(stack: Stack) -> int:
    return int((await stack.gw.social.comment(SUB, "42", "First words", None))["comment"]["id"])


async def comment_edit(stack: Stack) -> Go:
    cid = await comment(stack)
    return lambda: stack.gw.social.edit_comment(SUB, "42", cid, "Other words")


async def comment_delete(stack: Stack) -> Go:
    cid = await comment(stack)
    return lambda: stack.gw.social.delete_comment(SUB, "42", cid)


def listed(kind: str, *steps: dict[str, Any]) -> Callable[[Stack], Awaitable[Go]]:
    async def ready(stack: Stack) -> Go:
        for step in steps[:-1]:
            await applied(stack, await stack.gw.decks.propose_lists(SUB, kind, [step]))()
        return applied(stack, await stack.gw.decks.propose_lists(SUB, kind, [steps[-1]]))

    return ready


async def default_categories(stack: Stack) -> Go:
    await (await listed("templates", {"op": "create", "name": "Ramp"})(stack))()
    change = {"op": "set", "card": "Sol Ring", "categories": ["Ramp"]}
    return await listed("default_categories", change)(stack)


async def binder_change(stack: Stack) -> Go:
    out = await stack.gw.collection.add(SUB, [{"name": "Sol Ring", "quantity": 3}], source="test")
    row = out["added"][0]
    await stack.gw.collection._raw_rows(SUB, max_pages=10)
    remove = {"id": row["id"], "name": row["name"], "quantity": 1}
    return applied(stack, await stack.gw.decks.propose_collection(SUB, [], [remove]))


async def binder_clear(stack: Stack) -> Go:
    await stack.gw.collection.add(SUB, [{"name": "Sol Ring", "quantity": 3}], source="test")
    return applied(stack, await stack.gw.decks.propose_action(SUB, "clear_collection"))


async def profile(stack: Stack) -> Go:
    return applied(stack, await stack.gw.decks.propose_action(SUB, "profile", field="bio", bio="Hello"))


async def picture(stack: Stack) -> Go:
    import io

    from PIL import Image

    from mtg_gateway import profile as profile_mod

    out = io.BytesIO()
    Image.new("RGB", (40, 40), "red").save(out, format="PNG")
    await profile_mod.read(stack.gw.decks, SUB)
    return lambda: profile_mod.set_avatar(stack.gw.decks, SUB, out.getvalue())


async def deck_help(stack: Stack) -> Go:
    _help_ready(stack.ark)
    made = await stack.gw.decks.propose_action(
        SUB, "deck_help", deck_id="42", help_action="post", goals=WORDS, issues=WORDS
    )
    return applied(stack, made)


async def contest_enter(stack: Stack) -> Go:
    _contest_ready(stack.ark)
    stack.ark.account.entries.clear()
    made = await stack.gw.decks.propose_action(
        SUB, "contest_enter", deck_id="42", contest="880", summary="Ramp"
    )
    return applied(stack, made)


async def contest_leave(stack: Stack) -> Go:
    await (await contest_enter(stack))()
    made = await stack.gw.decks.propose_action(SUB, "contest_withdraw", deck_id="42", contest="880")
    return applied(stack, made)


async def removed_card(stack: Stack) -> Go:
    row = next(c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Cultivate")
    row["deletedAt"] = "2026-10-01T00:00:00Z"
    made = await stack.gw.decks.propose_action(SUB, "purge_removed", deck_id="42", card="Cultivate")
    return applied(stack, made)


ODD = {"category": "Odd"}
WAYS: dict[str, Callable[[Stack], Awaitable[Go]]] = {
    "edit": edit,
    "restore": restore,
    "details": details,
    "category renamed": categories({**ODD, "rename_to": "Mana"}),
    "category made": categories({"action": "create", "category": "Pets"}),
    "category deleted with its cards moved": categories(
        {"action": "delete", **ODD, "move_cards_to": "Even"},
    ),
    "custom cards": custom_cards,
    "copy": clone,
    "new deck in a folder": new_deck,
    "new package": new_package,
    "package settings": package_settings,
    "deck delete": deck_delete,
    "cover": cover,
    "deck moved": in_folders(lambda d, ids: d.move_deck(SUB, "201", ids["archive"])),
    "folder made": in_folders(lambda d, ids: d.create_folder(SUB, "Fresh")),
    "folder renamed": in_folders(lambda d, ids: d.rename_folder(SUB, ids["archive"], "Old decks")),
    "folder moved": in_folders(lambda d, ids: d.move_folder(SUB, ids["brews"], ids["archive"])),
    "folder deleted": in_folders(
        lambda d, ids: d.delete_folder(
            SUB, ids["commander"], "Commander", {"decks": 3, "packages": 1, "folders": 2}
        )
    ),
    "backup folder renamed": in_folders(lambda d, ids: backup_place.rename(d, SUB, ids["backup"], "Copies")),
    "tag added": in_folders(lambda d, ids: d.add_tag(SUB, "42", "budget")),
    "tag removed": tag_off,
    "person added": in_folders(lambda d, ids: d.social.add_collaborator(SUB, "42", 78)),
    "person removed": person_off,
    "comment edited": comment_edit,
    "comment deleted": comment_delete,
    "template": listed("templates", {"op": "create", "name": "Pets"}),
    "color tag": listed(
        "color_tags", {"op": "create", "name": "Cut"}, {"op": "edit", "name": "Cut", "color": "#00ff00"}
    ),
    "default categories": default_categories,
    "pinned card": listed("pins", {"op": "pin", "card": "Sol Ring"}),
    "binder": binder_change,
    "binder cleared": binder_clear,
    "profile": profile,
    "profile picture": picture,
    "help request": deck_help,
    "contest entry": contest_enter,
    "contest entry taken back": contest_leave,
    "removed card": removed_card,
}


async def _ready(stack: Stack, monkeypatch: pytest.MonkeyPatch, name: str) -> tuple[LateReads, Go]:
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0, raising=False)
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    late = LateReads(stack)
    go = await WAYS[name](stack)
    return late, go


@pytest.mark.parametrize("name", WAYS)
async def test_a_change_that_reads_back_late_once_is_not_said_to_have_failed(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    late, go = await _ready(stack, monkeypatch, name)
    late.times = 1
    out = await go()
    assert late.late, "no read was late, so nothing was tested"
    assert not isinstance(out, dict) or out.get("verified") is not False, out


@pytest.mark.parametrize("name", WAYS)
async def test_a_change_that_never_shows_is_still_said(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    late, go = await _ready(stack, monkeypatch, name)
    late.times = NEVER
    try:
        out = await go()
    except DeckError as exc:
        assert exc.kind in ("verify_mismatch", "not_found"), exc
    else:
        assert out["verified"] is False, out


@pytest.mark.parametrize(
    "change",
    [
        {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2},
        {"action": "remove", "card_name": "Cultivate"},
    ],
    ids=["count", "remove"],
)
async def test_a_deck_page_save_waits_for_a_late_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    slept: list[float] = []
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0123, raising=False)
    monkeypatch.setattr(api_module, "EDIT_REREAD_DELAY", 0.0123)
    real_sleep = decks_mod.asyncio.sleep

    async def sleep(delay: float, *a: Any, **k: Any) -> Any:
        slept.append(delay)
        return await real_sleep(0, *a, **k)

    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        late = LateReads(stack)
        late.times = 1
        await stack.gw.decks.get_deck(SUB, "42")
        monkeypatch.setattr(decks_mod.asyncio, "sleep", sleep)
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [change]}, csrf=csrf)
        assert late.late.count("/api/decks/42/") and slept.count(0.0123) == 1, (late.late, slept)
        d = r.json()
        assert r.status_code == 201 and d["applied"] is True and d["stale"] is False, r.text
    finally:
        await b.aclose()


async def test_a_read_that_fits_is_not_made_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0, raising=False)
    settled = decks_mod.settled
    answers = [1, 2, DeckError("unavailable", "x")]
    seen: list[Any] = []

    async def read() -> Any:
        seen.append(answers[len(seen)])
        if isinstance(seen[-1], Exception):
            raise seen[-1]
        return seen[-1]

    assert await settled(read, lambda v: v != 1) == 1 and len(seen) == 1
    seen.clear()
    assert await settled(read, lambda v: v != 2) == 2 and len(seen) == 2
    answers[1] = answers[2]
    seen.clear()
    assert await settled(read, lambda v: True) == 1 and len(seen) == 2


READS_ELSEWHERE = {
    ("decks.py", "_apply_collection"): "passes on what the binder's own read back found",
    ("lists_page.py", "done"): "passes on the result of the change",
    ("deck_extras.py", "lock_post"): "passes on the result of the change",
    ("profile_page.py", "profile_post"): "passes on the result of the change",
    ("profile_page.py", "picture_post"): "passes on the result of the change",
    ("collection.py", "update"): "compares Archidekt's own answer to the write; nothing is read again",
}


def _one_read(source: str, name: str) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()

    def judge(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        says = waits = False
        for n in ast.walk(fn):
            if isinstance(n, ast.Call):
                called = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
                waits = waits or called in ("settled", "_shares_with")
                if called == "DeckError" and n.args and isinstance(n.args[0], ast.Constant):
                    says = says or n.args[0].value == "verify_mismatch"
            if isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values, strict=True):
                    if isinstance(k, ast.Constant) and k.value == "verified":
                        says = says or not isinstance(v, ast.Constant)
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Subscript | ast.Tuple):
                says = says or "'verified'" in ast.unparse(n.targets[0])
        if says and not waits:
            out.add((name, fn.name))

    def walk(node: ast.AST, inside: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                nested = any(isinstance(x, ast.FunctionDef | ast.AsyncFunctionDef) for x in child.body)
                if not inside and not (nested and child.name.startswith("add_")):
                    judge(child)
                    continue
                walk(child, inside)
            else:
                walk(child, inside)

    walk(ast.parse(source), False)
    return out


def test_every_read_back_that_can_say_no_reads_once_more() -> None:
    found: set[tuple[str, str]] = set()
    for p in sorted(SRC.rglob("*.py")):
        found |= _one_read(p.read_text("utf-8"), p.name)
    assert found == set(READS_ELSEWHERE), found ^ set(READS_ELSEWHERE)


@pytest.mark.parametrize(
    "said",
    [
        "    if now != want:\n        raise DeckError('verify_mismatch', 'No.')\n",
        "    return {'verified': now == want}\n",
        "    out['verified'] = now == want\n",
    ],
)
def test_the_read_back_check_finds_a_planted_one(said: str) -> None:
    head = "async def save(self, want):\n    await self.write()\n"
    assert _one_read(f"{head}    now = await self.read()\n{said}", "planted.py") == {("planted.py", "save")}
    good = f"{head}    now = await settled(self.read, lambda x: x != want)\n{said}"
    assert _one_read(good, "planted.py") == set()


def test_the_late_reads_leave_the_decks_as_they_are(stack: Stack) -> None:
    before = copy.deepcopy(stack.ark.decks)
    LateReads(stack)
    assert stack.ark.decks == before
