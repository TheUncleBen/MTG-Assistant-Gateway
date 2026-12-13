"""The setup hub: one /install page with a section for Claude, Claude Code, ChatGPT, Codex,
the assistant skill and the Android app, and /install.md, both from one step list. The old
addresses keep working: /skill and /app lead to their section, and the downloads stay where they
were."""

from __future__ import annotations

import dataclasses
import html
import re
from pathlib import Path

import pytest

from mtg_gateway import setup_hub, ui

from .conftest import ANDROID_BROWSER_UA, GATEWAY, FakeIdP, Harness, make_settings, running
from .test_decks_and_proxy import Browser

REPO = Path(__file__).resolve().parent.parent
REPO_PLUGIN = REPO / "plugin"


@pytest.fixture
async def harness(tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    app_dir = tmp_path / "app-dist"
    app_dir.mkdir()
    (app_dir / "mtg-assistant-gateway.apk").write_bytes(b"PK\x03\x04" + b"\0" * 100)
    meta = '{"version_name": "0.7.24", "cert_sha256": "' + "ab" * 32 + '"}'
    (app_dir / "mtg-assistant-gateway.json").write_text(meta)
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", app_dir)
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        yield h


async def test_page_and_markdown_come_from_one_step_list(harness: Harness) -> None:
    """Every step of every section, as the step list writes it, is on the page and in the
    Markdown, numbered the same way: there is no second copy of the steps to drift."""
    b = Browser(harness)
    try:
        await b.login("/install")
        for key in setup_hub.SECTIONS:
            page = (await b.http.get(f"/install?for={key}")).text
            md = (await harness.http.get(f"/install.md?for={key}")).text
            ctx = setup_hub.Context(GATEWAY, "MTG Assistant Gateway", app={"cert_sha256": "ab" * 32})
            sec = setup_hub.section(key, ctx)
            assert f"## {sec.heading}" in md, key
            # a block the page alone carries (the QR code) is not in the Markdown
            md_blocks = setup_hub.section(key, dataclasses.replace(ctx, page=False)).blocks
            for block in sec.blocks:
                in_md = block in md_blocks
                if block.steps:
                    # the same number of numbered steps in each
                    ol = page.split(f"<h2>{html.escape(block.title or sec.heading)}</h2>", 1)[1]
                    ol = ol[ol.index("<ol class='setup'>") : ol.index("</ol>")]
                    assert ol.count("<li>") == len(block.steps), (key, block.title)
                for n, step in enumerate(block.steps, 1):
                    # (a step's last two words are glued with a no-break space: Q5)
                    plain = page.replace("\xa0", " ")
                    assert setup_hub.inline_html(step.text, GATEWAY) in plain, (key, step.text)
                    assert not in_md or f"{n}. {step.text}" in md, (key, step.text)
                for para in block.paras:
                    assert setup_hub.inline_html(para, GATEWAY) in page, (key, para)
                    assert not in_md or para in md, (key, para)
    finally:
        await b.aclose()


async def test_the_hub_has_every_section_with_steps_copy_buttons_and_icon(harness: Harness) -> None:
    b = Browser(harness)
    try:
        await b.login("/install")
        b.http.headers["User-Agent"] = ANDROID_BROWSER_UA  # the app is offered there only (IR-14)
        hub = (await b.http.get("/install")).text
        for key in ("claude", "claude-code", "chatgpt", "codex", "skill", "android"):
            assert f"href='/install?for={key}'" in hub, key
        gpt = (await b.http.get("/install?for=chatgpt")).text
        assert "<ol class='setup'>" in gpt and "data-copy='gpt-url'" in gpt
        assert re.search(r"href='/static/gateway-icon-connector.png\?v=[0-9a-f]{12}' download=", gpt)
        skill = (await b.http.get("/install?for=skill")).text
        assert "href='/skill/mtg-gateway.zip'" in skill and "data-copy='gpt-text'" in skill
        android = (await b.http.get("/install?for=android")).text.replace("\xa0", " ")  # Q5 glue
        assert "href='/app/mtg-assistant-gateway.apk'" in android and "0.7.24" in android
        assert "ab" * 32 in android
    finally:
        await b.aclose()


# Research notes, not instructions: where a fact came from, when it was tested, how sure we are.
RESEARCH_WORDING = re.compile(
    r"\(reported|reportedly|\breported by\b|not documented|documented by|undocumented|"
    r"OpenAI's (pages|help|documentation)|Anthropic's|according to (OpenAI|Anthropic)|"
    r"checked (with this gateway|on a|on the)|tested with this gateway|user report|\binferred\b|"
    r"unknown to us|\bverified\b|\b20\d\d-\d\d-\d\d\b",
    re.IGNORECASE,
)


async def test_no_section_reads_like_research_notes(harness: Harness) -> None:
    """The setup steps are plain instructions: no sources cited, no test dates, no hedges such
    as "(reported)" or "not documented", on the page or in the Markdown, for every section."""
    b = Browser(harness)
    try:
        await b.login("/install")
        for key in ("", *setup_hub.SECTIONS):
            query = f"?for={key}" if key else ""
            page = (await b.http.get(f"/install{query}")).text
            # the ChatGPT instructions box is text for the assistant (it names a `verified` field)
            page = re.sub(r"<textarea[^>]*>.*?</textarea>", "", page, flags=re.DOTALL)
            md = (await harness.http.get(f"/install.md{query}")).text
            for where, text in (("page", page), ("md", md)):
                found = [m.group(0) for m in RESEARCH_WORDING.finditer(text)]
                assert not found, (key or "hub", where, found)
    finally:
        await b.aclose()


async def test_old_addresses_keep_working(harness: Harness) -> None:
    # signed out: the downloads ask for the same sign-in as before; the pages read signed out (C2)
    for path, back in (("/skill/mtg-gateway.zip", "/skill"), ("/app/mtg-assistant-gateway.apk", "/app")):
        r = await harness.http.get(path)
        assert r.status_code == 302 and r.headers["location"] == f"/login?next={back}", path
    for path, section in (("/skill", "skill"), ("/app", "android")):
        r = await harness.http.get(path)
        assert r.status_code == 302 and r.headers["location"] == f"/install?for={section}", path
    assert (await harness.http.get("/install.md")).status_code == 200
    assert (await harness.http.get("/plugin/mtg-gateway.zip")).status_code == 200
    b = Browser(harness)
    try:
        await b.login("/install")
        for path, section in (("/skill", "skill"), ("/app", "android")):
            r = await b.http.get(path)
            assert r.status_code == 302 and r.headers["location"] == f"/install?for={section}", path
        assert (await b.http.get("/skill/mtg-gateway.zip")).status_code == 200
        assert (await b.http.get("/app/mtg-assistant-gateway.apk")).status_code == 200
        assert (await b.http.get("/app/latest.json")).json()["version_name"] == "0.7.24"
    finally:
        await b.aclose()


async def test_the_public_markdown_keeps_the_signed_in_parts_on_the_page(harness: Harness) -> None:
    md = (await harness.http.get("/install.md")).text
    assert "## Assistant skill" not in md and "## Android app" not in md  # the assistants' steps only
    assert "`?for=skill` and `?for=android`" in md
    skill = (await harness.http.get("/install.md?for=skill")).text
    assert f"They are on {GATEWAY}/install?for=skill after you sign in." in skill
    assert "<textarea" not in skill
    android = (await harness.http.get("/install.md?for=android")).text
    assert f"[Download the app (APK)]({GATEWAY}/app/mtg-assistant-gateway.apk)" in android
    assert "ab" * 32 not in android  # the facts are the signed-in page's


def test_connect_doc_points_at_the_hub() -> None:
    doc = (REPO / "docs" / "CONNECT.md").read_text(encoding="utf-8")
    assert "/install?for=skill" in doc and "/install?for=android" in doc


# -- the approved layout (F11, F12): the app list beside the steps, one orange button a section --


async def test_the_app_list_is_a_grouped_list_and_the_drop_down_marks_the_picked_app(
    harness: Harness,
) -> None:
    b = Browser(harness)
    try:
        await b.login("/install")
        b.http.headers["User-Agent"] = ANDROID_BROWSER_UA  # the app is offered there only (IR-14)
        hub = (await b.http.get("/install")).text
        # the purpose line under the title; the page is the standard's narrow column
        # (docs/UI-STANDARD.md: Install is a narrow page with an inset grouped list)
        assert "<div class='ui-head'><h1>Guided setup</h1></div><p class='ui-sub'>" in hub
        assert setup_hub.PURPOSE in hub and "class='wrap ui-narrow'" in hub
        # no app picked yet: the apps as one grouped list under the shared group label, each a
        # row to its steps; no drop-down beside it (two ways to the same place)
        assert (
            "<nav class='pick' aria-labelledby='pick-h'><section class='ygrp'>"
            "<h2 class='ui-group' id='pick-h'>Which app will you use?</h2><div class='rows'>" in hub
        )
        assert "<a class='yrow' href='/install?for=chatgpt'><span class='lbl'>ChatGPT</span>" in hub
        assert "<a class='yrow' href='/install?for=android'>" in hub and "<details class='drop'>" not in hub
        assert hub.count("Which app will you use?") == 1
        assert "Pick one to see only the steps that work there." not in hub
        assert "Other sections:" not in hub and "btn-primary' href='/install?for=" not in hub
        assert ".inst .cols" not in hub
        # the first screen: the intro, the phone note and the Connector URL; its address is a link
        addr = ui.whole_tokens(GATEWAY + "/install.md", "/_.:?&=|-")
        assert f"<a class='mdaddr' href='{GATEWAY}/install.md'><code>{addr}</code></a>" in hub
        assert f"<p>{setup_hub.INTRO}</p>" in hub.replace("&#x27;", "'")
        assert "data-copy='mcp-url'" in hub and "On a phone?" in hub
        # a picked app: named in the "Steps for:" drop-down and tinted in its list (aria-current),
        # every other app one press away there; no orange button
        claude = (await b.http.get("/install?for=claude")).text.replace("\xa0", " ")  # Q5 glue
        assert (
            "<a href='/install?for=claude' aria-current='true'>Claude: web, desktop, iPhone and Android</a>"
            in claude
        )
        assert claude.count("aria-current='true'") == 1 and "<nav class='pick'" not in claude
        assert "<a href='/install?for=android'>Android app</a>" in claude
        assert (
            "<span class='sfk'>Steps for:</span><span class='v'>Claude: web, desktop, iPhone and Android"
            "</span>" in claude
        )
        assert f"<a class='mdaddr' href='{GATEWAY}/install.md?for=claude'>" in claude
    finally:
        await b.aclose()


async def test_each_section_has_one_orange_button(harness: Harness) -> None:
    b = Browser(harness)
    try:
        await b.login("/install")
        expected = {
            "claude": ["Connect to Claude"],
            "claude-code": [],
            "chatgpt": ["Download the icon (PNG)"],
            "codex": [],
            "skill": ["Download the skill (ZIP)"],
            "android": ["Download the app (APK)"],
        }
        for key, orange in expected.items():
            page = (await b.http.get(f"/install?for={key}")).text
            found = re.findall(
                r"<a class='btn btn-primary(?: step-main)?' href='[^']*'[^>]*>(?:<svg.*?</svg> )?([^<]*)</a>",
                page,
            )
            assert found == orange, (key, found)
        claude = (await b.http.get("/install?for=claude")).text.replace("\xa0", " ")  # Q5 glue
        assert re.search(
            r"<a class='btn' href='/plugin/mtg-gateway.zip'><svg.*?</svg> Download the plugin \(ZIP\)</a>",
            claude,
        )
    finally:
        await b.aclose()


async def test_the_approved_wording_changes(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    b = Browser(harness)
    try:
        await b.login("/install")
        claude = (await b.http.get("/install?for=claude")).text.replace("\xa0", " ")  # Q5 glue
        # F12: the test step is a plain ask, not a tool name
        assert "Ask your assistant “Who am I on the MTG gateway?” It should answer with your name." in claude
        assert "whoami" not in claude.split("<h2>After connecting</h2>", 1)[1]
        android = (await b.http.get("/install?for=android")).text.replace("\xa0", " ")  # Q5 glue
        assert "Play Protect may warn that the developer is unknown. That is expected" in android
        # The owner (25 Oct): a Samsung phone installs nothing while Auto Blocker is on, updates included,
        # and Play Protect's offer to scan the app may be taken or not
        blocker = (
            "turn <strong>Auto Blocker</strong> off (Settings &gt; Security and privacy &gt; Auto Blocker)"
        )
        assert blocker in android
        assert "neither this app nor its updates" in android
        assert "It may also offer to scan the app first: scanning it or not are both fine." in android
        assert "with Auto Blocker still off on a Samsung phone" in android
        assert "Update saves the checked file to your Downloads" in android  # 0.7.47: no in-app installer
        assert "unverified" not in android
        # the Markdown keeps its lead and the same intro
        md = (await harness.http.get("/install.md")).text
        assert md.splitlines()[2] == f"{setup_hub.MD_LEAD} {setup_hub.INTRO}"
        assert "Ask your assistant “Who am I on the MTG gateway?” It should answer with your name." in md
    finally:
        await b.aclose()


async def test_without_an_app_file_the_page_speaks_to_members(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", tmp_path / "no-such-dir")
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        b = Browser(h)
        try:
            await b.login("/install")
            page = (await b.http.get("/install?for=android")).text
            assert "<h2>No app file on this gateway</h2>" in page
            assert (
                "<p>The person who runs this gateway hasn't added the app file yet. In the meantime, "
                "open this gateway's address in your phone's browser and add it to your home "
                "screen.</p>" in page
            )
            # the address in a copy row, not bold in the sentence (loop pass 4, A43)
            assert f"data-value='{GATEWAY}'" in page and f"<strong>{GATEWAY}</strong>" not in page
            assert "docs/ANDROID.md" not in page and "If you run the gateway" not in page
            # no odd way out of a setup page (review F6): the app list beside it is the way on
            assert "Back to decks" not in page and "btn-primary" not in page
        finally:
            await b.aclose()


APP_UA = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 16; wv) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.7.46"
}


async def test_app_mode_hides_android_choice(harness: Harness) -> None:
    """Review F6: inside the Android app, Guided setup offers no Android app download (only what
    makes sense on a platform is removed); its old address leads to Account, whose This app list
    has Check for app updates."""
    b = Browser(harness)
    try:
        await b.login("/install")
        app = (await b.http.get("/install", headers=APP_UA)).text
        assert "for=android" not in app.split("<main", 1)[1].split("</main>", 1)[0]
        assert "href='/install?for=skill'" in app and "href='/install?for=claude'" in app
        r = await b.http.get("/install?for=android", headers=APP_UA)
        assert r.status_code == 303 and r.headers["location"] == "/account"
        # an Android phone's browser keeps it
        web = (await b.http.get("/install", headers={"User-Agent": ANDROID_BROWSER_UA})).text
        assert "href='/install?for=android'" in web
    finally:
        await b.aclose()


def test_a_computer_shows_a_qr_code_that_opens_the_android_section_on_the_phone() -> None:
    """0.7.47 (owner, 2026-11-10: installing should be as easy as possible): the Android section
    carries a QR code of its own address, so a phone's camera opens it there. The page only: phones
    hide it (theme.py) and the Markdown leaves it out."""
    from mtg_gateway import theme

    url = "https://mtg.example.com"
    app = {"facts_html": "", "cert_sha256": "ab" * 32}
    ctx = setup_hub.Context(url, "MTG", app=app)
    page = setup_hub.section_html(setup_hub.section("android", ctx), ctx)
    want = setup_hub.phone_code_svg(f"{url}/install?for=android")
    assert want.startswith("<svg") and want in page
    assert "<div class='card qr-desk'><h2>On a computer?</h2>" in page
    assert f"aria-label='QR code for {url}/install?for=android'" in page
    assert page.index("qr-desk") < page.index("Download the app (APK)")
    md_ctx = setup_hub.Context(url, "MTG", app=app, page=False)
    md = setup_hub.section_md(setup_hub.section("android", md_ctx), md_ctx)
    assert "On a computer?" not in md and "<svg" not in md
    css = Path(theme.__file__).read_text(encoding="utf-8")
    assert "@media (hover:none) and (pointer:coarse){.qr-desk{display:none}}" in css
    assert ".qr-code svg{display:block;background:#fff" in css


@pytest.mark.parametrize("version", ["2027.01.05", "2026.12.24.1", "0.7.47"])
async def test_account_names_a_dated_app_version(harness: Harness, version: str) -> None:
    ua = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 16; wv) Chrome/140 Mobile Safari/537.36 "
        f"MTGAssistant/{version}"
    }
    b = Browser(harness)
    try:
        await b.login("/account")
        page = (await b.http.get("/account", headers=ua)).text
        assert "Check for app updates" in page and f">{version}<" in page
    finally:
        await b.aclose()
