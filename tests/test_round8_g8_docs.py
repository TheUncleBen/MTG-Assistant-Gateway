from __future__ import annotations

import re
from pathlib import Path

import pytest

from mtg_gateway import idp_sweep, link_disclosure, smallpage
from mtg_gateway.archidekt import BACKUP_FOLDER_NAME
from mtg_gateway.auth_provider import EXCHANGE_HINTS
from mtg_gateway.config import Settings
from mtg_gateway.modes import auto_waits_points
from mtg_gateway.scan.service import RESOLVE_WAIT_SECONDS

from .conftest import FakeIdP, Harness, make_settings, running
from .test_plugin_page import REPO_PLUGIN

ROOT = Path(__file__).resolve().parents[1]


def doc(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def flat(name: str) -> str:
    return " ".join(doc(name).split())


def test_using_says_who_likes_and_follows_as_the_tools_do() -> None:
    assert "An assistant can only propose them; each one waits for your own press." in flat("docs/USING.md")
    assert "No assistant can do those" not in flat("docs/USING.md")


def test_the_upgrade_notes_say_whether_the_version_before_dates_announces_this_one() -> None:
    old = re.compile(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
    version = doc("VERSION").strip()
    said = "0.7.47 and older don't announce this release." in flat("docs/UPGRADING.md")
    assert said == (old.fullmatch(version) is None), version


@pytest.mark.parametrize(
    ("name", "field"),
    [("MTG_WATCHLISTS_ENABLED", "watchlists_enabled"), ("MTG_WRITES_ENABLED", "writes_enabled")],
)
def test_the_readme_gives_the_defaults_of_the_code(name: str, field: str) -> None:
    assert Settings.__dataclass_fields__[field].default is not False
    text = flat("README.md")
    assert f"{name}=false` turns them off" in text
    assert f"{name}=true" not in text and f"default is off (`{name}" not in text


def test_the_readme_promises_no_backup_copy_of_a_deleted_deck() -> None:
    assert any(
        "deleting a deck makes no copy" in line for _, lines in link_disclosure.SECTIONS for line in lines
    )
    assert "but makes no backup copy on Archidekt" in flat("README.md")
    assert "a backup copy on Archidekt)" not in flat("README.md")


def test_the_docs_say_what_is_kept_of_the_binder() -> None:
    assert "nothing about them is stored here" not in flat("README.md")
    assert "the gateway stores none of it" not in flat("docs/API.md")
    for name in ("README.md", "docs/API.md"):
        assert "one made just before Clear binder empties it" in flat(name), name


def test_the_backup_folder_has_one_name_everywhere() -> None:
    files = [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), *(ROOT / "plugin").rglob("*.md")]
    for path in files:
        if path.name == "CHANGELOG.md":
            continue
        for found in re.findall(
            r"MTG Gateway backups", " ".join(path.read_text(encoding="utf-8").split()), re.I
        ):
            assert found == BACKUP_FOLDER_NAME, path.name


def test_history_counts_days_as_the_member_has_them() -> None:
    row = next(line for line in doc("docs/API.md").splitlines() if line.startswith("| `/history?deck_id=`"))
    assert "UTC" not in row and "the member's own days" in row


def test_operations_names_what_full_auto_waits_for_and_what_a_restore_brings_back() -> None:
    text = flat("docs/OPERATIONS.md")
    assert "a commander or companion change" in auto_waits_points()
    row = next(line for line in doc("docs/OPERATIONS.md").splitlines() if line.startswith("| `auto` |"))
    assert "a commander or companion change" in row
    for point in auto_waits_points():
        kind = re.sub(r" of more than .*", "", point).replace("restoring a snapshot", "a restore")
        assert kind in row or point.startswith("an edit of more than"), point
    assert "its categories with their names and switches, so a settings change can be undone too" in text
    assert "the last 200 audit rows" not in text and "30-day totals per counter" not in text
    assert "the last 7, 30 or 90 days" in text


def test_a_restore_warns_that_deleted_members_come_back() -> None:
    text = flat("docs/OPERATIONS.md")
    part = text[text.index("- **Restore:**") : text.index("## Rotating secrets")]
    assert "The data of members who deleted it since then comes back as well" in part
    assert "delete those members again" in part


def test_capabilities_has_no_name_that_was_itself() -> None:
    assert "was Run test" not in doc("docs/CAPABILITIES.md")


def test_scanning_gives_the_wait_of_the_code() -> None:
    text = flat("docs/SCANNING.md")
    assert f"up to {RESOLVE_WAIT_SECONDS:g} seconds, and is then turned away" in text
    assert "turned away (HTTP 429, `busy`) rather than queued" not in text


def test_the_docs_quote_sign_in_messages_the_gateway_shows() -> None:
    expired = smallpage.EXPIRED_APP.split(". ")[0]
    unreachable = smallpage.IDP_UNREACHABLE.split(". ")[0]
    token = EXCHANGE_HINTS["id_token"]
    for name in ("docs/CONNECT.md", "docs/IDP-AUTHENTIK.md", "docs/TROUBLESHOOTING.md"):
        text = flat(name)
        assert expired in text, name
        assert "was started in a different browser" not in text.replace(expired, ""), name
    for name in ("docs/IDP-AUTHENTIK.md", "docs/TROUBLESHOOTING.md", "docs/OPERATIONS.md"):
        assert unreachable in flat(name), name
        assert "can't be reached to confirm your access" not in flat(name), name
    for name in ("docs/IDP-AUTHENTIK.md", "docs/TROUBLESHOOTING.md"):
        quote = re.search(r"… (could not [^*]+ID token)\*", flat(name))
        assert quote and quote.group(1) in token, name
    assert f"To turn it on, follow {idp_sweep.SETUP}." in flat("docs/IDP-AUTHENTIK.md")
    assert "**Delete data…**" in doc("docs/IDP-OTHERS.md")


def test_android_says_where_pulling_down_works() -> None:
    text = flat("docs/ANDROID.md")
    assert "It is not offered on the scanner, on the Goldfish page or the sign-in pages" in text
    assert "**App**" not in text
    assert "`android-check` job: the unit tests, lint and a release build" in text


def test_every_patch_of_the_research_service_is_described() -> None:
    text = doc("docs/DEPLOY.md")
    for path in (ROOT / "docker" / "mystic-forge" / "patches").glob("*.patch"):
        assert f"`{path.name}`" in text, path.name


def test_deploy_names_the_archidekt_alerts_as_the_page_does() -> None:
    text = flat("docs/DEPLOY.md")
    assert "A new alert on Archidekt" not in text
    assert "keeps **From Archidekt** at **Alerts and push**" in text


def test_the_skill_page_says_where_chatgpt_works() -> None:
    text = flat("docs/SKILL.md")
    assert "only supports the connector itself on the web" not in text
    assert "it works in the ChatGPT Android app too" in text


def test_the_docs_send_members_to_the_page_that_has_it() -> None:
    joining, using, running_it = (flat(f"docs/{n}.md") for n in ("ONBOARDING", "USING", "OPERATIONS"))
    assert "disconnect an app under Account › Assistants" in joining
    assert "disconnect them under Account › Assistants too" in joining
    assert "`https://mtg.example.com/account/details`" in joining and "press **Delete my data…**" in joining
    assert "**Push notifications** under Account › Account details" in using
    assert "opens Account › Account details in the Android app" in running_it


def test_using_names_the_decks_two_menus() -> None:
    text = flat("docs/USING.md")
    for name in ("Playtest on Archidekt", "Play on EDHPlay", "Goldfish", "Run test"):
        assert f"- **{name}** (under **Test and play**)" in text, name
    assert "**Test** in the banner" not in text
    assert "the list of sideboard and maybeboard (Side and maybe)" in text


async def test_the_table_of_addresses_says_which_ask_for_a_sign_in(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mtg_gateway.plugin_page.PLUGIN_DIRS", (REPO_PLUGIN,))
    table = doc("docs/PLUGIN.md").split("## What the gateway serves", 1)[1].split("\nThe archive", 1)[0]
    said = {m[1]: m[2] for m in re.finditer(r"^\| `(/[^`]+)`[^|]*\| (yes|no)\b", table, re.M)}
    assert {"/install", "/install.md", "/skill", "/skill/mtg-gateway.zip", "/app", "/app/latest.json"} <= set(
        said
    )
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        for path, asks in said.items():
            url, login = path, False
            for _ in range(3):
                r = await h.http.get(url, headers={"Accept": "text/html", "Sec-Fetch-Mode": "navigate"})
                login = r.status_code == 401 or "/login" in r.headers.get("location", "")
                if login or "location" not in r.headers:
                    break
                url = r.headers["location"].removeprefix(h.settings.public_url)
            assert login == (asks == "yes"), (path, r.status_code, r.headers.get("location"))
    for name in ("docs/CONNECT.md", "docs/DEPLOY.md"):
        assert "PLUGIN.md#what-the-gateway-serves" in doc(name), name


DOCS_AND_SKILL = [
    ROOT / "README.md",
    *sorted((ROOT / "docs").glob("*.md")),
    *sorted(REPO_PLUGIN.rglob("*.md")),
]
NOTHING_BEFORE_YOUR_YES = (
    "**deck changes** need the user's own yes. ",
    "nothing changes until you",
    "nothing changes until a proposal",
    "nothing happens until you press a button yourself. which",
    "only writes after you approve",
    "writes only after the user approves",
    "a settings change you approve)",
    "nothing is public or indexed",
    "only you can see your decks",
)


@pytest.mark.parametrize("path", DOCS_AND_SKILL, ids=lambda p: p.name)
def test_no_document_says_that_every_change_waits_for_your_yes(path: Path) -> None:
    words = re.sub(r"\s+", " ", path.read_text().lower())
    for said in NOTHING_BEFORE_YOUR_YES:
        assert said not in words, (path.name, said)


def test_the_documents_name_the_places_as_the_pages_do() -> None:
    assert "What you save in the app" not in flat("docs/USING.md")
    assert "the Test menu" not in flat("docs/CAPABILITIES.md")
    assert "AI apps stay connected" not in flat("docs/ONBOARDING.md")
    assert "Every page except the guide" in flat("docs/DEPLOY.md")
    for name in (
        "docs/USING.md",
        "docs/DEPLOY.md",
        "docs/UPGRADING.md",
        "docs/OPERATIONS.md",
        "README.md",
        "docs/ANDROID.md",
        "docs/ARCHITECTURE.md",
        "docs/ONBOARDING.md",
    ):
        text = flat(name)
        for gone in (
            "once on the Account page",
            "link form on the Account page",
            "card of their Account page",
            "on their Account page in the",
            "opens their Account page in the app, ticks",
            "use your own Account page",
            "Push notifications card on the",
            "On the Account page in the app, the member ticks",
            "Account page shows each member the date",
            "Account page shows when the session stops",
            "stays on the Account page afterwards",
            "Account page shows whether it's on",
            "told so on the Account page",
            "once on the `/account` page",
        ):
            assert gone not in text, (name, gone)


@pytest.mark.parametrize("path", DOCS_AND_SKILL, ids=lambda p: p.name)
def test_archidekts_lists_go_by_the_name_of_their_page(path: Path) -> None:
    assert not re.search(r"Binder › (?:\*\*)?Lists", path.read_text(encoding="utf-8")), path.name
