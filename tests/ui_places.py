# ruff: noqa: E501
from __future__ import annotations

import asyncio
import json
import time

LONG_MODEL = "An Unusually Long Card Name, the Wanderer of the Endless Plains"
GONE = "deletedeck1"
DONE = "undoable1"
SCAN = "scansession1"


def _custom(cid: int, name: str, owner: int) -> dict:
    return {
        "id": cid,
        "owner": owner,
        "frontName": name,
        "frontTypes": "Creature",
        "frontSubTypes": "Human Advisor",
        "frontImageUrl": f"https://cdn.example/{cid}.png",
        "hasBack": False,
        "setCode": "CST",
        "collectorNumber": "001",
    }


def _reports(server) -> None:
    from .test_history_page import store_report
    from .test_report_solo_forge import FORGE_SOLO

    db = server.db
    store_report(db, "user-1", "r2")
    row = db._one("SELECT goldfish_json FROM reports WHERE id = 'r2'", ())
    used = [
        {"name": "Smothering Tithe", "model": "abc123abc123", "yours": True, "changed_at": 1_790_000_000},
        {"name": LONG_MODEL, "model": "def456def456", "yours": False, "changed_at": 1_790_000_000},
    ]
    goldfish = {**json.loads(row["goldfish_json"]), "kept_models": used}
    store_report(db, "user-1", "r3", goldfish=None)
    going = {
        "state": "running",
        "job_id": "job-1",
        "games_requested": 5,
        "queued_at": int(time.time()) - 300,
        "seats": ["Liesa Test Deck", "Precon 1", "Precon 2", "Precon 3"],
        "result": {"games": 2, "games_requested": 5},
    }
    with db.tx() as c:
        c.execute("UPDATE reports SET goldfish_json = ? WHERE id = 'r2'", (json.dumps(goldfish),))
        c.execute(
            "UPDATE reports SET forge_state = 'running', forge_json = ? WHERE id = 'r3'",
            (json.dumps(going),),
        )
    svc = server.app.state.gateway.reports
    read = svc.get

    def get(sub: str, rid: str) -> dict:
        out = read(sub, rid)
        if rid == "r2":
            out["forge_solo"] = json.loads(json.dumps(FORGE_SOLO))
        return out

    svc.get = get


def _changes(server) -> None:
    from mtg_gateway.decks import REVIEW_PAGE, current_client
    from mtg_gateway.pages import BROWSER_CLIENT_ID

    decks = server.app.state.gateway.decks

    async def make() -> dict[str, str]:
        current_client.set(BROWSER_CLIENT_ID)
        done = await decks.propose("user-1", "45", [{"action": "add", "card_name": "Opt"}])
        await decks.apply("user-1", done["proposal_id"], via=REVIEW_PAGE, version=1)
        gone = await decks.propose_action("user-1", "delete_deck", deck_id="45")
        return {done["proposal_id"]: DONE, gone["proposal_id"]: GONE}

    made = asyncio.run(make())
    with server.db.tx() as c:
        for was, now in made.items():
            c.execute("UPDATE proposals SET id = ? WHERE id = ?", (now, was))


def stock(server) -> None:
    ark = server.ark
    me = ark.users["alice"]["id"]
    mentor = _custom(41, "Grizzled Mentor", me)
    ark.account.customs["alice"] = [mentor]
    ark.decks[45].setdefault("customCards", []).append(
        {"id": 3101, "quantity": 2, "categories": ["Artifact"], "card": mentor}
    )
    ark.decks[47].setdefault("customCards", []).append(
        {"id": 3102, "quantity": 1, "categories": ["Creature"], "card": _custom(42, "Quiet Archivist", 79)}
    )
    ark.decks[45]["cards"][0]["notes"] = "Keep this one: it is signed."
    ark.account.pins["alice"] = [
        {"id": 31, "card": ark.account._card(9003), "notes": "for Meren", "modifier": "Normal", "quantity": 1}
    ]
    ark.forum_threads[880] = {"title": "Contest 880", "section": "Contests", "type": 7, "owner": "amy"}
    ark.account.entries[880] = []
    _changes(server)
    _reports(server)
    with server.db.tx() as c:
        c.execute(
            "INSERT INTO watch_lists (sub, name, created_at) VALUES ('user-1', 'Trade binder wants', 0)"
        )
    now = int(time.time())
    server.app.state.gateway.scan.store.save(
        {
            "id": SCAN,
            "owner_sub": "user-1",
            "name": "Saturday trade binder, first pass",
            "status": "open",
            "source": "scan",
            "items": [{"name": "Sol Ring", "quantity": 1}],
            "created_at": now,
            "updated_at": now,
        }
    )


PACKAGES = {
    "ok": True,
    "packages": [
        {
            "id": "46",
            "name": "Ramp package",
            "budget": "$50 or less",
            "formats": "Commander",
            "private": False,
        }
    ],
    "more": False,
}
REMOVAL = {
    "ok": True,
    "needs_confirm": True,
    "why": "This removes 12 cards from the deck.",
    "proposal_id": "p1",
    "version": 1,
}

PAGES = [
    "/forum/thread/880",
    "/history/reports/r2",
    "/history/reports/r3",
    f"/proposals/{GONE}",
]

PLACES: dict[str, list[dict]] = {
    "/cards?q=s": [
        {
            "what": "a found card opened a second time",
            "root": ".cardview > .box, .cardview .box",
            "go": """async (go) => {
              const pic = await go.find('main li .pic[data-card]');
              pic.click();
              await go.find('.cardview .box');
              await go.close();
              pic.click();
            }""",
        },
    ],
    "/watchlist": [
        {
            "what": "a card opened from a search box's own menu",
            "root": ".cardview > .box, .cardview .box",
            "go": """async (go) => {
              const field = document.querySelector('#site-q');
              if (!field.checkVisibility()) (await go.find('.topbar .searchbtn')).click();
              go.type(await go.find('#site-q'), 'sol');
              go.menu(await go.find('.suggest-list li[role=option][data-name]'));
              await go.item(/^Open card/);
            }""",
        },
        {
            "what": "the menu of a watched deck",
            "go": """async (go) => {
              go.menu(await go.find(() => [...document.querySelectorAll('.tr[id^=wr-]')].find((r) => !r.querySelector('.wcard[data-card]'))));
            }""",
        },
    ],
    "/decks/47": [
        {
            "what": "a custom card in someone else's deck",
            "go": """async (go) => { (await go.row((c) => c.dataset.customId)).click(); }""",
        },
    ],
    "/decks/45": [
        {
            "what": "Remove several cards",
            "go": """async (go) => {
              go.menu(await go.row((c) => !c.dataset.notes && !c.dataset.customId));
              await go.item(/^Remove from/);
            }""",
        },
        {
            "what": "Remove a card with a note",
            "go": """async (go) => {
              go.menu(await go.row((c) => c.dataset.notes));
              await go.item(/^Remove from/);
            }""",
        },
        {
            "what": "Change printing from the card menu",
            "go": """async (go) => {
              const on = document.body.getAttribute('data-watchlist');
              document.body.removeAttribute('data-watchlist');
              go.menu(await go.row((c) => !c.dataset.notes && !c.dataset.customId));
              if (on !== null) document.body.setAttribute('data-watchlist', on);
              await go.item(/printing/i);
            }""",
        },
        {
            "what": "a custom card",
            "go": """async (go) => { (await go.row((c) => c.dataset.customId)).click(); }""",
        },
        {
            "what": "a card picked in the quick add box",
            "go": """async (go) => {
              go.type(await go.find('#quick'), 'Sol Ring');
              document.querySelector('#quick').form.requestSubmit();
            }""",
        },
        {
            "what": "the printing of a card picked in the quick add box",
            "go": """async (go) => {
              go.type(await go.find('#quick'), 'Sol Ring');
              document.querySelector('#quick').form.requestSubmit();
              (await go.find('#ap-print')).click();
            }""",
        },
    ],
    "/decks/50": [
        {
            "what": "a category taken out of the deck",
            "go": """async (go) => {
              go.menu(await go.find('.deckview .stack h2'));
              await go.item(/^In deck/);
            }""",
        },
    ],
    "/decks/45/settings": [
        {
            "what": "a category saved",
            "go": """async (go) => { (await go.find('#catform li[data-cat] input[type=checkbox]', true)).click(); }""",
        },
        {
            "what": "a collaborator added",
            "go": """async (go) => {
              const who = await go.find('#collabname');
              const names = JSON.parse(who.getAttribute('data-options') || '[]').map((n) => (n && n.name) || n);
              who.value = names[0] || 'amy';
              who.closest('form').requestSubmit();
            }""",
        },
    ],
    "/collection/wants": [
        {
            "what": "the printing of a pinned card",
            "go": """async (go) => {
              go.menu(await go.find('.tr[data-kind=pin]'));
              await go.item(/printing/i);
            }""",
        },
    ],
    "/binder": [
        {
            "what": "the menu of a saved list",
            "go": "async (go) => { go.menu(await go.find('.yrow.wlrow')); }",
        },
    ],
    "/decks?view=list&show=packages": [
        {
            "what": "a package added to a deck",
            "go": """async (go) => {
              go.menu(await go.find('[data-deck-id][data-package="1"]'));
              await go.item(/^Add to a deck/);
            }""",
        },
    ],
    "/history/reports/r2": [
        {
            "what": "a card from the report's own table",
            "go": """async (go) => {
              go.menu(await go.find('.rv-cards .tr[data-card]', true));
              await go.item(/^Open card/);
            }""",
        },
    ],
    "/forum/thread/700001": [
        {
            "what": "a link in the forum editor",
            "go": """async (go) => { (await go.find('.rt button[data-mark=link]', true)).click(); }""",
        },
    ],
    f"/proposals/{DONE}": [
        {
            "what": "the change to undo",
            "go": """async (go) => { (await go.find('form[data-undo-box] button', true)).click(); }""",
        },
    ],
    f"/scan?delete={SCAN}": [
        {
            "what": "delete a saved scan",
            "root": ".confirmbar",
            "go": """async (go) => {
              if (document.querySelector('.confirmbar')) return;
              (await go.find('ul.sessions li[data-id] .btn-outline-danger')).click();
            }""",
        },
    ],
}
