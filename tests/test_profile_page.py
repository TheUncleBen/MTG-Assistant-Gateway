from __future__ import annotations

import html
import io
import re

import pytest

from mtg_gateway import profile, profile_page

from .conftest import Stack, aged_stamp, stack_with
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import Browser, call, linked_user, structured

stack_options = stack_with(SHIPPED)
WHO = "alice"
P, E, D = "/account/details/profile", "/account/details/email", "/account/details/defaults"


def _png(size: tuple[int, int] = (64, 64), fmt: str = "PNG") -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(out, format=fmt)
    return out.getvalue()


async def _member(stack: Stack) -> tuple[Browser, str]:
    token = await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/account")
    return b, token


@pytest.fixture
async def member(stack: Stack):
    profile_page.forget_all("user-1")
    for d in (profile_page._PROFILE, profile_page._COUNT, profile_page._LIST):
        d.clear()
    b, token = await _member(stack)
    b.token = token
    try:
        yield b
    finally:
        await b.aclose()


def _stamp(b: Browser) -> str:
    return aged_stamp(b.h.settings, "press:user-1")


async def _post(b: Browser, path: str = "/account/profile", **data):
    data.setdefault("csrf", await b.csrf("/account/details"))
    data.setdefault("shown", _stamp(b))
    return await b.http.post(path, data=data)


def _said(text: str, words: str) -> bool:
    return words in text or html.escape(words) in text


def _card(page: str, card_id: str) -> str:
    rest = page.split(f"id='{card_id}'", 1)[1]
    ends = [i for i in (rest.find("</div><div class='card'"), rest.find("</main>")) if i >= 0]
    return rest[: min(ends)] if ends else rest


async def test_the_four_cards_follow_the_mockup_while_linked(member: Browser) -> None:
    page = (await member.http.get(P)).text
    assert "<h1>Archidekt profile</h1>" in page and "<h2>On Archidekt only</h2>" in page
    assert "<h2>Archidekt profile</h2>" not in page
    assert "<h1>Email and alerts on\u00a0Archidekt</h1>" in (await member.http.get(E)).text
    assert "<h1>New device defaults</h1>" in (await member.http.get(D)).text
    prof = _card(page, "profile")
    assert "A JPEG or PNG up to 1 MB." in prof
    assert "Shown on your decks and comments on Archidekt. Archidekt says if a name is taken." in prof
    assert "value='alice' maxlength='150'" in prof
    assert "<textarea id='pr-bio'" in prof and "role='toolbar'" not in prof and "Preset" not in prof
    assert (
        "<button class='primary'><span>Save<span class='save-rest'> profile</span></span></button>" in prof
        and "Each save keeps a copy of your old profile under History." in prof
    )
    assert "Upload a picture…" in prof and "data-box-open='picture'" in prof
    box = page.split("id='picture' role='dialog'", 1)[1]
    assert "Change your Archidekt profile picture" in page
    assert "Choose a JPEG or PNG up to 1 MB. The gateway checks the type and size" in box
    assert _said(box, "an assistant can't change your picture.")
    assert "accept='image/jpeg,image/png'" in box and "Use this picture" in box
    mail = _card((await member.http.get(E)).text, "email")
    for label, help_text in (
        ("Other members can contact me", "Lets members message you through Archidekt."),
        ("Archidekt's newsletter", "Occasional email about the site."),
        ("Email me when someone comments", "On your decks and your forum posts."),
        ("Archidekt alerts", "Shows Archidekt's alerts in the bell."),
    ):
        assert _said(mail, label) and _said(mail, help_text), label
    assert "saves to Archidekt" not in mail and "when you press it" not in mail
    assert "id='pr-contactable' type='checkbox' name='on' value='1' checked" in mail
    assert "id='pr-newsletter' type='checkbox' name='on' value='1'>" in mail
    assert "id='pr-site_notifications' type='checkbox' name='on' value='1' checked>" in mail
    defs = _card((await member.http.get(D)).text, "defaults")
    assert _said(
        defs,
        "What Archidekt starts with on a device you haven't set up yet.",
    )
    assert "saves when you change it" not in defs
    for label in (
        "Deck view",
        "Group by",
        "Sort by",
        "Price sources",
        "One printing per card",
        "Use my default categories",
        "Search game",
        "Show custom uploads",
    ):
        assert label in defs, label
    assert (
        "<option value='card' selected>Card</option>" in defs
        and "<option value='paper' selected>Paper</option>" in defs
    )
    only = _card(page, "archidekt-only")
    assert (
        "Your password, email, Patreon link and account deletion are changed on Archidekt's own site." in only
    )
    assert only.count("<a ") == 1 and f"href='{profile_page.ON_ARCHIDEKT_URL}'" in only
    assert profile_page.ON_ARCHIDEKT_URL == "https://archidekt.com/" and "Open Archidekt</a>" in only
    assert "target='_blank' rel='noopener noreferrer'" in only and "password, which" not in only
    assert "/static/profile.js" in page
    assert "blob:" in (await member.http.get(P)).headers["content-security-policy"]


async def test_the_cards_are_not_drawn_while_archidekt_is_not_linked(stack: Stack) -> None:
    b = Browser(stack.h)
    try:
        await b.login("/account")
        page = (await b.http.get("/account/details")).text
        assert (
            "Archidekt profile" not in page and "id='email'" not in page and "On Archidekt only" not in page
        )
        for path in (P, E, D):
            r = await b.http.get(path)
            assert r.status_code == 303 and r.headers["location"] == "/account/details/archidekt", path
        assert "data-bell" in page
        assert (await b.http.get("/notifications/count")).json() == {"ok": True, "unseen": 0}
        page = (await b.http.get("/notifications")).text
        assert "Link your Archidekt account to see its alerts here." in page
        assert "<a class='btn btn-plain' href='/account/details/archidekt'>Link Archidekt</a>" in page
    finally:
        await b.aclose()


async def test_a_switch_and_a_drop_down_save_on_the_members_press(member: Browser, stack: Stack) -> None:
    me = stack.ark.account.profile(WHO)
    r = await _post(member, action="email", switch="newsletter", on="1")
    assert r.status_code == 303 and r.headers["location"] == f"{E}?ok=email", re.findall(
        r"role=.alert.>([^<]*)", r.text
    )
    assert me["profile"]["newsletterable"] is True
    page = (await member.http.get(r.headers["location"])).text
    assert "<div class='notice ok' role='status'>Saved on Archidekt.</div>" in _card(page, "email")
    assert "id='pr-newsletter' type='checkbox' name='on' value='1' checked" in page
    r = await _post(member, action="email", switch="site_notifications", on="0")
    assert r.status_code == 303 and me["accountSettings"]["noArchidektNotifications"] is True
    r = await _post(member, action="email", switch="site_notifications", on="1")
    assert me["accountSettings"]["noArchidektNotifications"] is False
    r = await _post(member, action="preference", preference="deck_view", value="grid")
    assert r.status_code == 303 and r.headers["location"] == f"{D}?ok=defaults"
    assert me["accountSettings"]["deckView"] == profile.DECK_VIEWS["grid"]
    r = await _post(member, action="preference", preference="use_default_categories", on="0")
    assert r.status_code == 303 and me["accountSettings"]["noUseDefaultCategories"] is True
    r = await member.http.post(
        "/account/profile",
        data={
            "csrf": await member.csrf("/account/details"),
            "shown": _stamp(member),
            "action": "preference",
            "preference": "search_game",
            "value": "arena",
        },
        headers={"Accept": "application/json"},
    )
    assert r.json() == {"ok": True, "notice": "Saved on Archidekt.", "verified": True}
    assert me["accountSettings"]["searchGame"] == 3
    rows = stack.h.app.state.gateway.db._conn.execute(
        "SELECT state, changes_json, created_by_client FROM proposals WHERE kind='action'"
    ).fetchall()
    assert len(rows) == 6, rows
    assert all(r[0] == "applied" and '"action": "profile"' in r[1] and r[2] == "__browser__" for r in rows), (
        rows
    )
    applied = stack.h.app.state.gateway.db._conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE event='proposal_applied' AND detail_json LIKE '%review_page%'"
    ).fetchone()[0]
    assert applied == 6


async def test_bio_and_username_save_as_their_own_writes_with_the_notice(
    member: Browser, stack: Stack
) -> None:
    me = stack.ark.account.profile(WHO)
    r = await _post(
        member, action="profile", username="alice", bio="Commander player in Leeds.\nHappy to trade."
    )
    assert r.status_code == 303 and r.headers["location"] == f"{P}?ok=profile&saved=bio"
    assert profile.bio_words(me["profile"]["bio"]) == "Commander player in Leeds.\nHappy to trade."
    page = (await member.http.get(r.headers["location"])).text
    assert "Profile saved on Archidekt: bio. Read back." in _card(page, "profile")
    assert "Commander player in Leeds.\nHappy to trade.</textarea>" in page
    r = await _post(
        member, action="profile", username="alice_two", bio="Commander player in Leeds.\nHappy to trade."
    )
    assert r.headers["location"] == f"{P}?ok=profile&saved=username"
    assert me["username"] == "alice_two"
    page = (await member.http.get(P)).text
    assert "value='alice_two' maxlength='150'" in page
    sent = len([c for c in stack.ark.calls if c[0] == "PATCH"])
    r = await _post(
        member, action="profile", username="alice_two", bio="Commander player in Leeds.\nHappy to trade."
    )
    assert r.headers["location"] == f"{P}?ok=profile&saved="
    assert len([c for c in stack.ark.calls if c[0] == "PATCH"]) == sent
    page = (await member.http.get(r.headers["location"])).text
    assert profile_page.NOTHING_CHANGED in _card(page, "profile")


async def test_archidekts_refusal_shows_in_the_panel_with_the_typed_words(
    member: Browser, stack: Stack
) -> None:
    r = await _post(member, action="profile", username="amy", bio="")
    assert r.status_code == 400, r.headers
    prof = _card(r.text, "profile")
    assert "<div class='notice error' role='alert'>" in prof and "amy" in prof
    assert "value='amy' maxlength='150'" in prof
    assert stack.ark.account.profile(WHO)["username"] == "alice"
    r = await _post(member, action="email", switch="spam", on="1")
    assert r.status_code == 400 and "switch must be one of" in _card(r.text, "email")
    r = await member.http.post(
        "/account/profile",
        data={
            "csrf": await member.csrf("/account/details"),
            "shown": _stamp(member),
            "action": "email",
            "switch": "spam",
            "on": "1",
        },
        headers={"Accept": "application/json"},
    )
    assert r.status_code == 400 and r.json()["ok"] is False and "switch must be one of" in r.json()["message"]
    r = await member.http.post(
        "/account/profile", data={"csrf": "0" * 32, "action": "email", "switch": "newsletter"}
    )
    assert r.status_code == 403
    from mtg_gateway.clickguard import form_stamp

    before = len(stack.ark.calls)
    fresh = form_stamp(stack.h.settings.session_secret, "press:user-1")
    for shown in (fresh, "", "1.deadbeef"):
        r = await member.http.post(
            "/account/profile",
            data={
                "csrf": await member.csrf("/account/details"),
                "shown": shown,
                "action": "email",
                "switch": "newsletter",
                "on": "1",
            },
            headers={"Accept": "application/json"},
        )
        assert r.status_code == 400 and "only just drawn" in r.json()["message"], shown
    assert stack.ark.account.profile(WHO)["profile"]["newsletterable"] is False
    assert not [c for c in stack.ark.calls[before:] if c[0] in ("PATCH", "PUT", "POST")]


async def test_an_assistant_never_applies_a_profile_change_or_uploads_a_picture(
    member: Browser, stack: Stack
) -> None:
    token = member.token
    p = structured(
        await call(
            stack.h, token, "propose_profile_change", {"field": "email", "switch": "newsletter", "on": True}
        )
    )
    assert p["ok"] and p["assistant_may_apply"] is False
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert out["ok"] is False
    assert stack.ark.account.profile(WHO)["profile"]["newsletterable"] is False
    for path in ("/account/profile", "/account/picture"):
        r = await stack.h.http.post(
            path, data={"action": "email"}, headers={"Authorization": f"Bearer {token}"}
        )
        assert r.status_code in (302, 401, 403) and not stack.ark.account.uploads, (path, r.status_code)
    tools = [t.name for t in (await stack.h.list_tools())] if hasattr(stack.h, "list_tools") else []
    assert not any("avatar" in t or "picture" in t for t in tools)


async def test_the_picture_is_checked_and_sent_on_the_members_press(member: Browser, stack: Stack) -> None:
    csrf = await member.csrf("/account/details")
    r = await member.http.post(
        "/account/picture", data={"csrf": csrf}, files={"picture": ("me.png", _png(), "image/png")}
    )
    assert r.status_code == 303 and r.headers["location"] == f"{P}?ok=picture", r.text
    assert stack.ark.account.uploads and stack.ark.account.uploads[-1][0] == WHO
    page = (await member.http.get(r.headers["location"])).text
    assert "Picture saved on Archidekt and read back." in _card(page, "profile")
    assert stack.ark.account.profile(WHO)["profile"]["avatar"].startswith(
        "https://storage.example.com/avatars/"
    )
    n = len(stack.ark.account.uploads)
    for name, data, kind, says in (
        ("me.gif", _png(fmt="GIF"), "image/gif", "not a picture the gateway can read. Use JPEG or PNG."),
        ("me.txt", b"not a picture", "text/plain", "not a picture the gateway can read"),
        ("big.png", b"\x89PNG" + b"x" * 1_000_100, "image/png", "larger than 1 MB"),
    ):
        r = await member.http.post(
            "/account/picture", data={"csrf": csrf}, files={"picture": (name, data, kind)}
        )
        assert r.status_code == 400 and says in r.text, (name, r.status_code)
        assert (
            "id='picture' role='dialog' aria-modal='true' aria-labelledby='picture-title' data-open" in r.text
        ), (name, r.text.split("id='picture'")[1][:160])
        assert len(stack.ark.account.uploads) == n
    r = await member.http.post("/account/picture", data={"csrf": csrf})
    assert r.status_code == 400 and "Choose a picture first." in r.text
    r = await member.http.post(
        "/account/picture", data={"csrf": "0" * 32}, files={"picture": ("me.png", _png(), "image/png")}
    )
    assert r.status_code == 403 and len(stack.ark.account.uploads) == n
    with_scripts = await member.http.post(
        "/account/picture",
        data={"csrf": csrf},
        files={"picture": ("me.jpg", _png(fmt="JPEG"), "image/jpeg")},
        headers={"Accept": "application/json"},
    )
    assert with_scripts.json() == {
        "ok": True,
        "notice": "Picture saved on Archidekt and read back.",
        "verified": True,
    }
    page = (await member.http.get(f"{P}?picture=1")).text
    assert "id='picture' role='dialog' aria-modal='true' aria-labelledby='picture-title' data-open" in page
    r = await member.http.get("/account/details?picture=1")
    assert r.status_code == 303 and r.headers["location"] == f"{P}?picture=1#profile"


async def test_collection_visibility_public_asks_once_more(member: Browser, stack: Stack) -> None:
    me = stack.ark.account.profile(WHO)
    page = (await member.http.get("/collection")).text
    vis = page.split("id='visibility'", 1)[1].split("</div>", 1)[0]
    assert "Private</b></span><span><span class='muted'>only you can see it</span>" in vis
    assert "data-box-open='col-vis'" in vis and "Make it public…" in vis
    assert (
        "Make your binder public?" in page and "Keep it private" in page and "Make it public</button>" in page
    )
    assert (
        "Anyone can then see every card you own, with finish and condition, on your Archidekt profile."
        in page
    )
    assert "hidden>" in page.split("id='col-vis' role='dialog'", 1)[1][:200]
    assert (
        "data-open"
        in (await member.http.get("/collection?visibility=1")).text.split("id='col-vis' role='dialog'", 1)[1][
            :200
        ]
    )
    r = await _post(member, action="collection_public", on="1", next="/collection")
    assert r.status_code == 303 and r.headers["location"] == "/collection?visibility=1"
    assert me["profile"]["is_collection_public"] is False
    r = await _post(member, action="collection_public", on="1", confirmed="1", next="/collection")
    assert r.status_code == 303 and r.headers["location"] == "/collection?ok=public#visibility"
    assert me["profile"]["is_collection_public"] is True
    page = (await member.http.get(r.headers["location"])).text
    vis = page.split("id='visibility'", 1)[1]
    assert (
        "Public</b></span><span><span class='muted'>anyone can see it on your Archidekt profile</span>" in vis
    )
    assert "Make it private</button>" in vis and "Your binder is public on Archidekt." in vis
    r = await _post(member, action="collection_public", on="0", next="/collection")
    assert (
        r.headers["location"] == "/collection?ok=private#visibility"
        and me["profile"]["is_collection_public"] is False
    )
    assert "Your binder is private on Archidekt." in (await member.http.get(r.headers["location"])).text
    rows = stack.h.app.state.gateway.db._conn.execute(
        "SELECT changes_json, created_by_client FROM proposals WHERE kind='action' ORDER BY rowid"
    ).fetchall()
    assert len(rows) == 2, rows
    assert all('"field": "collection_public"' in r[0] and r[1] == "__browser__" for r in rows), rows


async def test_the_bell_count_and_list_are_read_after_the_page_and_kept_a_short_while(
    member: Browser, stack: Stack
) -> None:
    db = stack.h.app.state.gateway.db
    await stack.gw.notifier.drain()
    db.dismiss_gateway_alerts("user-1", None)
    db.mark_gateway_alerts_seen("user-1")
    stack.ark.account.notes[WHO] = [
        {"notificationType": "DeckThread", "text": "amy commented on “Meren”", "linkId": 42, "seen": False},
        {"notificationType": "ForumThread", "text": "bob replied", "selfId": 7, "seen": False},
        {"notificationType": "News", "text": "Spoiler season", "linkId": 55, "seen": True},
    ]
    stack.ark.calls.clear()
    page = (await member.http.get("/")).text
    assert not [c for c in stack.ark.calls if "notification" in c[1]]
    assert "<a class='icon-btn bell' href='/notifications' aria-label='Alerts'" in page
    assert "<span class='n' hidden aria-hidden='true'></span>" in page and "/static/bell.js" in page
    row = page.split("<li class='ui-card ui-need' data-bell-row hidden>", 1)[1].split("</li>", 1)[0]
    assert "<span data-bell-n>0</span> new <span data-bell-word>alerts</span>" in row
    assert "href='/notifications' data-bell-open>" in row and "Open alerts</a>" in row
    r = await member.http.get("/notifications/count")
    assert r.json() == {"ok": True, "unseen": 2} and r.headers["cache-control"] == "no-store"
    await member.http.get("/notifications/count")
    assert len([c for c in stack.ark.calls if "notificationCount" in c[1]]) == 1
    r = await member.http.get("/notifications", headers={"Accept": "application/json"})
    d = r.json()
    assert d["ok"] and d["unseen"] == 2 and d["unread"] == 2
    kept = {a["title"]: a for a in db.gateway_alerts("user-1", kinds=("archidekt",))}
    assert set(kept) == {"Archidekt · Deck comment", "Archidekt · Forum reply", "Archidekt · News"}
    assert kept["Archidekt · Deck comment"]["path"] == "/decks/42"
    assert kept["Archidekt · Forum reply"]["path"] == "/forum/thread/7"
    news = kept["Archidekt · News"]
    assert news["path"] == "https://archidekt.com/news/55" and news["read_at"] is not None
    assert f"href='/notifications/open/{news['id']}' target='_blank' rel='noopener'>" in d["html"]
    r = await member.http.get(f"/notifications/open/{news['id']}", follow_redirects=False)
    assert r.headers["location"] == "https://archidekt.com/news/55"
    assert (await member.http.get("/notifications/count")).json()["unseen"] == 0
    page = (await member.http.get("/notifications")).text
    assert "<title>Alerts" in page and "amy commented on “Meren”" in page
    assert "href='/account/details/email'>Email and alerts on Archidekt</a>" in page
    assert "aria-current=page" in page.split("class='icon-btn bell'", 1)[1][:160]


async def test_the_bell_stays_quiet_when_archidekt_cannot_be_asked(member: Browser, stack: Stack) -> None:
    db = stack.h.app.state.gateway.db
    await stack.gw.notifier.drain()
    db.dismiss_gateway_alerts("user-1", None)
    db.mark_gateway_alerts_seen("user-1")
    db._conn.execute("UPDATE archidekt_links SET archidekt_user_id=''")
    db._conn.commit()
    r = await member.http.get("/notifications/count")
    assert r.status_code == 200 and r.json() == {"ok": True, "unseen": 0}
    r = await member.http.get("/notifications", headers={"Accept": "application/json"})
    box = html.unescape(r.json()["html"])
    assert r.status_code == 200 and "Archidekt's alerts couldn't be read" in box
    assert (await member.http.get("/")).status_code == 200
    for path in (P, E, D):
        page = (await member.http.get(path)).text
        assert _said(
            page, "Archidekt can't be reached right now, so your profile and settings can't be shown."
        )
        assert "id='pr-" not in page, path
    assert (await member.http.get("/collection")).status_code == 200


def test_a_notification_opens_the_gateways_own_page_where_it_has_one() -> None:
    from mtg_gateway import alerts_push

    rows = [
        ("ForumThread", {"selfId": 7}, "/forum/thread/7"),
        ("Global", {"linkId": 8}, "/forum/thread/8"),
        ("Sticky", {"linkId": 9}, "/forum/thread/9"),
        ("Features", {"linkId": 10}, "/forum/thread/10"),
        ("DeckThread", {"linkId": 42}, "/decks/42"),
        ("Profile", {"linkId": "dave"}, "/users/dave"),
        ("Profile", {"linkId": "Amy B."}, "/users/Amy%20B."),
        ("News", {"linkId": 55}, "https://archidekt.com/news/55"),
        ("Contest", {"linkId": 12}, "https://archidekt.com/contest/discussion/12"),
        ("Profile", {"linkId": 123}, "https://archidekt.com/user/123"),
        ("Odd", {}, "/notifications"),
    ]
    for kind, extra, want in rows:
        url = profile.notification_url({"notificationType": kind, **extra})
        assert alerts_push.path_for({"kind": kind, "url": url}) == want, (kind, url)


def test_the_profile_cards_without_a_profile_say_so() -> None:
    cards = profile_page.cards(None, "c")
    assert set(cards) == {"profile", "email", "defaults"}
    for name, card in cards.items():
        assert _said(card, "Archidekt can't be reached right now") and "id='pr-" not in card, name
    assert profile_page.account_cards(None, "c") == "".join(cards.values())
    assert profile_page.collection_visibility(None, "c", "sub") == ""


async def test_a_link_from_another_site_reads_no_notifications(member: Browser, stack: Stack) -> None:
    stack.ark.calls.clear()
    page = (await member.http.get("/notifications", headers={"Sec-Fetch-Site": "cross-site"})).text
    assert not [c for c in stack.ark.calls if "notification" in c[1]]
    assert "href='/notifications'" in page and "Show my alerts" in page
    page = (await member.http.get("/notifications", headers={"Sec-Fetch-Site": "same-origin"})).text
    assert [c for c in stack.ark.calls if c[1].endswith("notifications/")]
    assert "Show my alerts" not in page


async def test_unlinking_forgets_the_profile_bell_and_list_counts(member: Browser, stack: Stack) -> None:
    from mtg_gateway import account_lists

    await member.http.get(P)
    await member.http.get("/notifications/count")
    account_lists._COUNTS["user-1"] = (10**12, {"pins": 3})
    assert "user-1" in profile_page._PROFILE and "user-1" in profile_page._COUNT
    stack.h.app.state.gateway.decks.unlink("user-1")
    assert "user-1" not in profile_page._PROFILE and "user-1" not in profile_page._COUNT
    assert "user-1" not in account_lists._COUNTS


async def test_group_by_sort_and_price_sources_are_on_the_page_with_archidekts_choices(
    member: Browser, stack: Stack
) -> None:
    page = (await member.http.get(D)).text
    for name in ("group_by", "sort_by", "price_source_1", "price_source_2"):
        assert f"id='pr-{name}'" in page, name
    for words in (
        "Categories (multiple)",
        "Canlander pts",
        "EDHREC Rank",
        "Mana value (default)",
        "TCG Land (MXN)",
    ):
        assert words in page, words
    assert "<option value='card kingdom' selected>" in page and "<option value='tcgplayer' selected>" in page
    r = await _post(member, action="preference", preference="price_source_1", value="mana pool")
    assert r.status_code == 303
    assert stack.ark.account.profile(WHO)["accountSettings"]["deckPrices"] == [6, 2]
    page = (await member.http.get(D)).text
    assert "<option value='mana pool' selected>" in page


async def test_a_slow_archidekt_never_holds_the_account_page(stack: Stack, monkeypatch) -> None:
    import asyncio

    profile_page.forget_all("user-1")
    profile_page._PROFILE.clear()
    b, _token = await _member(stack)
    monkeypatch.setattr(profile_page, "PROFILE_WAIT", 0.2)
    gate = asyncio.Event()
    real = profile.read

    async def slow(decks, sub):
        await gate.wait()
        return await real(decks, sub)

    monkeypatch.setattr(profile, "read", slow)
    try:
        page = await asyncio.wait_for(b.http.get("/account/details"), 1)
        assert page.status_code == 200 and "Archidekt profile" in page.text
        page = await asyncio.wait_for(b.http.get(P), 5)
        assert page.status_code == 200
        assert _said(page.text, "Archidekt can't be reached right now, so your profile")
        gate.set()
        for _ in range(50):
            if "user-1" in profile_page._PROFILE:
                break
            await asyncio.sleep(0.02)
        assert "user-1" in profile_page._PROFILE
        page = await b.http.get(P)
        assert not _said(page.text, "Archidekt can't be reached right now, so your profile")
    finally:
        gate.set()
        await b.aclose()


async def test_pages_loaded_while_archidekt_hangs_share_one_profile_read(stack: Stack, monkeypatch) -> None:
    import asyncio

    profile_page.forget_all("user-1")
    profile_page._PROFILE.clear()
    b, _token = await _member(stack)
    monkeypatch.setattr(profile_page, "PROFILE_WAIT", 0.05)
    gate = asyncio.Event()
    started = 0
    real = profile.read

    async def slow(decks, sub):
        nonlocal started
        started += 1
        await gate.wait()
        return await real(decks, sub)

    monkeypatch.setattr(profile, "read", slow)
    try:
        for path in (P, E, D, P, E):
            assert (await b.http.get(path)).status_code == 200
        reads = [t for t in asyncio.all_tasks() if t.get_coro().__name__ == "read_profile"]
        assert started == 1 and len(reads) == 1, reads
    finally:
        gate.set()
        await asyncio.sleep(0.05)
        await b.aclose()


async def test_a_picture_that_was_not_read_back_says_so(member: Browser, stack: Stack, monkeypatch) -> None:
    read = profile.read

    async def without_picture(decks, sub, *a, **kw):
        got = await read(decks, sub, *a, **kw)
        return {
            **got,
            "profile": {**(got.get("profile") or {}), "avatar": "https://storage.example.com/old.png"},
        }

    csrf = await member.csrf("/account/details")
    monkeypatch.setattr(profile, "read", without_picture)
    r = await member.http.post(
        "/account/picture", data={"csrf": csrf}, files={"picture": ("me.png", _png(), "image/png")}
    )
    assert r.status_code == 303 and r.headers["location"] == f"{P}?ok=picture_unconfirmed", r.text
    page = _card((await member.http.get(r.headers["location"])).text, "profile")
    assert "read-back didn't confirm it" in html.unescape(page) and "and read back." not in page
