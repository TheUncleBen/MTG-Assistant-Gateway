"""The public install page and the self-served plugin marketplace and archive."""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from mtg_gateway import plugin_page, setup_hub

from .conftest import GATEWAY, FakeIdP, Harness, make_settings, running
from .test_decks_and_proxy import Browser

REPO = Path(__file__).resolve().parent.parent
REPO_PLUGIN = REPO / "plugin"


@pytest.fixture
async def harness(tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        yield h


def test_repository_plugin_files_are_well_formed() -> None:
    for name in ("mtg-gateway", "mtg-gateway-operator"):
        root = REPO_PLUGIN / name
        manifest = json.loads((root / ".claude-plugin" / "plugin.json").read_text())
        assert manifest["name"] == name
        portable = json.loads((root / "plugin.json").read_text())
        assert portable["name"] == name
        skills = sorted(p.parent.name for p in root.glob("skills/*/SKILL.md"))
        assert skills, name
        for skill in root.glob("skills/*/SKILL.md"):
            head = skill.read_text().split("---", 2)[1]
            assert f"name: {skill.parent.name}" in head
            assert "description:" in head
    # The repository copy has no address: it is filled in from MTG_GATEWAY_URL or by the gateway.
    repo_mcp = json.loads((REPO_PLUGIN / "mtg-gateway" / ".mcp.json").read_text())
    assert repo_mcp["mcpServers"]["mtg-gateway"] == {"type": "http", "url": "${MTG_GATEWAY_URL:-}"}
    marketplace = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert {p["name"] for p in marketplace["plugins"]} == {"mtg-gateway", "mtg-gateway-operator"}
    assert all(p["source"].startswith("./plugin/") for p in marketplace["plugins"])


async def test_marketplace_and_archive_are_public_and_consistent(harness: Harness) -> None:
    mp = await harness.http.get("/plugin/marketplace.json")
    assert mp.status_code == 200
    doc = mp.json()
    assert doc["name"] == "mtg-gateway"
    (entry,) = doc["plugins"]
    assert entry["name"] == "mtg-gateway"
    assert entry["source"]["source"] == "archive"
    sha = entry["source"]["sha256"]
    assert entry["source"]["url"] == f"{GATEWAY}/plugin/mtg-gateway.zip?v={sha}"
    assert mp.headers["cache-control"] == "no-cache"

    z = await harness.http.get(f"/plugin/mtg-gateway.zip?v={sha}")
    assert z.status_code == 200
    assert z.headers["content-type"] == "application/zip"
    assert hashlib.sha256(z.content).hexdigest() == entry["source"]["sha256"]
    assert z.headers["etag"] == f'"{entry["source"]["sha256"]}"'

    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = zf.namelist()
    assert all(n.startswith("mtg-gateway/") for n in names)
    for required in (
        "mtg-gateway/.claude-plugin/plugin.json",
        "mtg-gateway/.mcp.json",
        "mtg-gateway/plugin.json",
        "mtg-gateway/mcp.json",
        "mtg-gateway/skills/mtg-gateway/SKILL.md",
        "mtg-gateway/skills/mtg-gateway/reference/tools.md",
        "mtg-gateway/skills/setup-mtg-gateway/SKILL.md",
    ):
        assert required in names, required
    assert not any("/.git/" in n for n in names)
    # The served copy carries this gateway's own address, for both plugin formats.
    for connector in ("mtg-gateway/.mcp.json", "mtg-gateway/mcp.json"):
        servers = json.loads(zf.read(connector))["mcpServers"]
        assert servers["mtg-gateway"]["url"] == f"{GATEWAY}/mcp", connector
    portable = json.loads(zf.read("mtg-gateway/mcp.json"))["mcpServers"]["mtg-gateway"]
    assert portable["type"] == "streamable-http"

    # Same bytes every time, so the pinned digest stays valid.
    again = await harness.http.get("/plugin/mtg-gateway.zip")
    assert again.content == z.content


def test_plugin_short_name_follows_the_owners_name() -> None:
    assert plugin_page.plugin_slug("MTG Assistant Gateway") == "mtg-gateway"
    assert plugin_page.plugin_slug("Deck Helper") == "deck-helper"
    assert plugin_page.plugin_slug("  Kim's   Cards!! ") == "kim-s-cards"
    assert plugin_page.plugin_slug("!!!") == "mtg-gateway"
    assert len(plugin_page.plugin_slug("x" * 100)) == plugin_page.SLUG_MAX
    # Nothing that could break the skills' YAML front matter or a JSON string.
    assert plugin_page.plugin_label('Deck: "Helper" <b>') == "Deck Helper b"


async def test_owner_named_gateway_serves_no_project_name_or_link(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With MTG_SERVER_NAME set, nothing a stranger can fetch names this project or links to
    its repository: the plugin, its connector and skills take the owner's name."""
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    async with running(Harness(make_settings(tmp_path, server_name="Deck Helper"), idp)) as h:
        mp = (await h.http.get("/plugin/marketplace.json")).json()
        (entry,) = mp["plugins"]
        assert mp["name"] == entry["name"] == "deck-helper"
        sha = entry["source"]["sha256"]
        assert entry["source"]["url"] == f"{GATEWAY}/plugin/deck-helper.zip?v={sha}"
        assert "/deck-helper:setup-mtg-gateway" in entry["description"]
        assert (await h.http.get("/plugin/mtg-gateway.zip")).status_code == 404

        z = await h.http.get("/plugin/deck-helper.zip")
        assert z.status_code == 200 and hashlib.sha256(z.content).hexdigest() == sha
        assert 'filename="deck-helper.zip"' in z.headers["content-disposition"]
        zf = zipfile.ZipFile(io.BytesIO(z.content))
        names = zf.namelist()
        assert all(n.startswith("deck-helper/") for n in names)
        assert "deck-helper/skills/deck-helper/SKILL.md" in names
        assert "deck-helper/skills/setup-mtg-gateway/SKILL.md" in names
        for connector in ("deck-helper/.mcp.json", "deck-helper/mcp.json"):
            servers = json.loads(zf.read(connector))["mcpServers"]
            assert list(servers) == ["deck-helper"] and servers["deck-helper"]["url"] == f"{GATEWAY}/mcp"
        for manifest in ("deck-helper/plugin.json", "deck-helper/.claude-plugin/plugin.json"):
            doc = json.loads(zf.read(manifest))
            assert doc["name"] == "deck-helper" and doc["author"] == {"name": "Deck Helper"}
            assert "homepage" not in doc
        skill = zf.read("deck-helper/skills/deck-helper/SKILL.md").decode()
        assert skill.startswith("---\nname: deck-helper\n")
        texts = {n: zf.read(n).decode() for n in names}
        texts["/install.md"] = (await h.http.get("/install.md")).text
        texts["/install"] = (await h.http.get("/install")).text
        texts["/plugin/marketplace.json"] = json.dumps(mp)
        texts["/healthz"] = (await h.http.get("/healthz")).text
        for where, text in texts.items():
            # The setup skill's command keeps its one name everywhere (the owner asked for it by name).
            text = text.replace("setup-mtg-gateway", "")
            for needle in ("MTG Assistant Gateway", "mtg-gateway", "TheUncleBen", "MTG-Assistant-Gateway"):
                assert needle not in text, (where, needle)
        setup = zf.read("deck-helper/skills/setup-mtg-gateway/SKILL.md").decode()
        assert setup.startswith("---\nname: setup-mtg-gateway\n")
        assert "claude plugin install deck-helper@deck-helper" in texts["/install.md"]
        assert "codex mcp add deck-helper" in texts["/install.md"]


async def test_install_pages(harness: Harness) -> None:
    b = Browser(harness)
    try:
        await b.login("/install")
        await _check_install_pages(harness, b)
    finally:
        await b.aclose()


async def _check_install_pages(harness: Harness, b: Browser) -> None:
    picker = await b.http.get("/install")
    assert picker.status_code == 200
    for key in setup_hub.CLIENTS:
        assert f"href='/install?for={key}'" in picker.text
    assert "claude plugin install" not in picker.text  # steps only after a client is picked
    # A signed-in page: the member's navigation is on it (tab bar on phones and in the app, rail,
    # the picture that opens the Account page), like every other page of the site.
    assert "<nav class='tabbar'" in picker.text and "class='icon-btn acct' href='/account'" in picker.text
    in_app = await b.http.get("/install", headers={"User-Agent": "Mozilla/5.0 MTGAssistant/1.0"})
    assert in_app.status_code == 200 and "<nav class='tabbar'" in in_app.text

    page = await b.http.get("/install?for=claude-code")
    assert page.status_code == 200
    assert f"claude plugin marketplace add {GATEWAY}/plugin/marketplace.json" in page.text
    assert "claude plugin install mtg-gateway@mtg-gateway" in page.text
    assert "codex mcp add" not in page.text
    page = await b.http.get("/install?for=claude")
    assert "/plugin/mtg-gateway.zip" in page.text
    assert "modal=add-custom-connector" in page.text
    assert "connectorUrl=https%3A%2F%2Fmtg.test%2Fmcp" in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert "class='icon-btn acct' href='/account'" in page.text

    md = await harness.http.get("/install.md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/plain")
    assert "claude plugin install mtg-gateway@mtg-gateway" in md.text
    assert f"{GATEWAY}/mcp" in md.text
    assert "never paste a password" in md.text
    assert "install.md?for=chatgpt" in md.text  # no ?for=: every client, plus how to narrow it
    assert "codex mcp add" in md.text and "Developer mode" in md.text

    landing = await b.http.get("/")
    assert "href='/install'" in landing.text


async def test_install_steps_narrow_to_one_client(harness: Harness) -> None:
    md = (await harness.http.get("/install.md?for=ChatGPT")).text
    assert "## ChatGPT" in md and "Developer mode" in md
    assert "claude plugin install" not in md and "codex mcp add" not in md
    # The agent rules and the blocked-tool fallback are always included.
    assert "Do not retry it" in md
    assert f"{GATEWAY}/proposals" in md and f"{GATEWAY}/scan" in md
    assert "install.md?for=" not in md

    b = Browser(harness)
    try:
        await b.login("/install")
        page = (await b.http.get("/install?for=chatgpt")).text
        assert "Does not work on" in page and "href='/install?for=claude'" in page
        assert "modal=add-custom-connector" not in page

        # An unknown value falls back to the picker / the full Markdown, never an error.
        assert (await b.http.get("/install?for=<script>")).status_code == 200
    finally:
        await b.aclose()
    assert "<script>" not in (await harness.http.get("/install?for=<script>")).text
    assert "codex mcp add" in (await harness.http.get("/install.md?for=nope")).text


def test_connector_icon_fits_chatgpts_upload_limit() -> None:
    """ChatGPT's custom connector form takes a PNG of at most 10 KB."""
    from PIL import Image

    path = REPO / "src" / "mtg_gateway" / "static" / plugin_page.CONNECTOR_ICON_PATH.rsplit("/", 1)[1]
    data = path.read_bytes()
    assert len(data) <= plugin_page.CONNECTOR_ICON_MAX_BYTES == 10 * 1024
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
        assert im.format == "PNG"
        assert im.size == (plugin_page.CONNECTOR_ICON_PX, plugin_page.CONNECTOR_ICON_PX)


async def test_chatgpt_steps_offer_the_name_description_url_and_icon_to_copy(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ChatGPT steps hand over what its form asks for, the name taken from
    MTG_SERVER_NAME, and the icon downloads without signing in (on a phone too)."""
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    async with running(Harness(make_settings(tmp_path, server_name="Deck Helper"), idp)) as h:
        icon = await h.http.get(plugin_page.CONNECTOR_ICON_PATH)  # no session cookie
        assert icon.status_code == 200 and icon.headers["content-type"] == "image/png"
        assert len(icon.content) <= plugin_page.CONNECTOR_ICON_MAX_BYTES

        md = (await h.http.get("/install.md?for=chatgpt")).text
        assert "Name: `Deck Helper`" in md
        assert f"Description: `{plugin_page.SERVER_DESCRIPTION}`" in md
        assert f"Connector URL: `{GATEWAY}/mcp`" in md
        assert f"{GATEWAY}{plugin_page.CONNECTOR_ICON_PATH}" in md

        b = Browser(h)
        try:
            await b.login("/install")
            page = await b.http.get("/install?for=chatgpt")
        finally:
            await b.aclose()
        text = page.text
        # (each value is drawn whole and copied whole from its data-value: loop pass 1, P3.1; loop
        # pass 4, A1.2: a technical value breaks only at its parts)
        assert "<code id='gpt-name' class='copyval'" in text and "data-value='Deck Helper'>" in text
        desc = html.escape(plugin_page.SERVER_DESCRIPTION)
        assert "<pre id='gpt-desc' class='copyval copytext'" in text and f"data-value='{desc}'>" in text
        assert "<code id='gpt-url' class='copyval'" in text and f"data-value='{GATEWAY}/mcp'>" in text
        for key in ("gpt-name", "gpt-desc", "gpt-url"):
            assert f"data-copy='{key}'" in text
        # what runs the Copy buttons
        assert re.search(r"<script src='/static/export.js\?v=[0-9a-f]{12}' defer></script>", text)
        icon = plugin_page.CONNECTOR_ICON_PATH
        assert re.search(rf"href='{icon}\?v=[0-9a-f]{{12}}' download='deck-helper-icon.png'", text)
        # Numbered steps, the same in the page and the plain-text version.
        assert text.count("<li>") >= 12 and "12. Sign in with the account the owner gave you." in md


async def test_missing_plugin_folder_gives_503(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (tmp_path / "nowhere",))
    assert plugin_page.plugin_dir() is None
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        assert (await h.http.get("/plugin/marketplace.json")).status_code == 503
        assert (await h.http.get("/plugin/mtg-gateway.zip")).status_code == 503
        assert (await h.http.get("/install")).status_code == 200
