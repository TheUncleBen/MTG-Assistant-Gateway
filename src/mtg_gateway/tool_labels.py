from __future__ import annotations

from typing import NamedTuple


class ToolWords(NamedTuple):
    name: str
    ask: str


TOOLS: dict[str, ToolWords] = {
    "whoami": ToolWords("Who am I", "Who am I on the MTG gateway?"),
    "account_status": ToolWords("Account status", "Is my Archidekt account linked?"),
    "list_my_decks": ToolWords("List my decks", "List my decks"),
    "get_deck": ToolWords("Read a deck", "Read my deck"),
    "parse_decklist": ToolWords("Read a deck list", "Read this deck list"),
    "propose_new_deck": ToolWords("Propose a new deck", "Make me a new deck"),
    "propose_deck_changes": ToolWords("Propose deck changes", "Change my deck"),
    "check_deck_changes": ToolWords("Check deck changes", "Check these changes"),
    "check_new_deck": ToolWords("Check a new deck", "Check this new deck before you propose it"),
    "list_my_proposals": ToolWords("List my changes", "List my changes"),
    "amend_proposal": ToolWords("Amend a change", "Amend that change"),
    "withdraw_proposal": ToolWords("Withdraw a change", "Take that change back"),
    "combine_proposals": ToolWords("Combine changes", "Combine those proposals"),
    "show_waiting_changes": ToolWords("Show waiting changes", "What is waiting for my approval?"),
    "confirm_waiting": ToolWords("Apply several from a chat card", "Apply several (a chat card's button)"),
    "get_apply_result": ToolWords("Follow an apply from a chat card", "Is the apply done? (a chat card)"),
    "get_proposal": ToolWords("Read a proposal from its chat card", "Is it still waiting? (a chat card)"),
    "proposal_status": ToolWords("Read a proposal", "Show me that change"),
    "list_snapshots": ToolWords("List snapshots", "List my deck snapshots"),
    "propose_restore_snapshot": ToolWords("Propose a restore", "Put my deck back to that snapshot"),
    "propose_deck_categories": ToolWords("Propose category changes", "Add, delete or rename a deck category"),
    "propose_custom_card_changes": ToolWords(
        "Propose custom card changes", "Put one of my custom cards in this deck"
    ),
    "apply_proposal": ToolWords("Apply a change", "Apply that change"),
    "confirm_proposal": ToolWords("Apply or reject from a chat card", "Apply (a chat card's button)"),
    "undo_proposal": ToolWords("Undo from a chat card", "Undo (a chat card's button)"),
    "propose_rest": ToolWords("Propose the rest of a change", "Propose the rest (a chat card's button)"),
    "reject_proposal": ToolWords("Reject a change", "Reject that change"),
    "get_snapshot": ToolWords("Read a snapshot", "Show me that snapshot"),
    "propose_deck_details": ToolWords("Propose deck settings", "Change my deck's settings"),
    "propose_clone_deck": ToolWords("Propose a copy of a deck", "Copy this deck into my decks"),
    "get_deck_comments": ToolWords("Read deck comments", "Read the comments on this deck"),
    "get_forum": ToolWords("Read the forum", "Read Archidekt's forum"),
    "propose_account_action": ToolWords(
        "Propose an Archidekt account action", "Bookmark this deck, or comment on it"
    ),
    "propose_delete_deck": ToolWords("Propose deleting a deck", "Delete my deck"),
    "get_deck_collaborators": ToolWords("Read deck collaborators", "Who can edit my deck?"),
    "get_my_profile": ToolWords("Read my Archidekt profile", "Show my Archidekt profile"),
    "get_my_notifications": ToolWords("Read my Archidekt alerts", "Any new alerts?"),
    "propose_profile_change": ToolWords("Propose a profile or settings change", "Change my Archidekt bio"),
    "get_registration_pdf": ToolWords("Make a deck registration sheet", "Make a registration PDF"),
    "list_card_packages": ToolWords("List card packages", "List card packages"),
    "propose_add_package": ToolWords("Propose adding a card package", "Add my Fetches package to this deck"),
    "get_my_lists": ToolWords("Read my Archidekt lists", "List my category templates"),
    "propose_list_change": ToolWords("Propose a change to my lists", "Add a color tag called Cut, red"),
    "parse_deck_export": ToolWords("Read an Archidekt export", "Read this Archidekt export"),
    "deck_stats": ToolWords("Deck statistics", "Show my deck's statistics"),
    "compare_decks": ToolWords("Compare two decks", "Compare two decks"),
    "run_deck_report": ToolWords("Run a test report", "Run a test report"),
    "list_deck_reports": ToolWords("List test reports", "List my test reports"),
    "get_deck_report": ToolWords("Read a test report", "Show me that test report"),
    "play_more_games": ToolWords("Play more games", "Play more games on that report"),
    "propose_delete_report": ToolWords("Ask to delete a report", "Delete that test report"),
    "remove_card_model": ToolWords("Remove a card model", "Remove my card model for this card"),
    "propose_delete_snapshot": ToolWords("Ask to delete a snapshot", "Delete that snapshot"),
    "propose_delete_scan_session": ToolWords("Ask to delete a scan", "Delete that scan"),
    "resolve_cards": ToolWords("Find exact printings", "Which printing is this card?"),
    "card_printings": ToolWords("List a card's printings", "Show me this card's printings"),
    "save_scan_session": ToolWords("Save a scan", "Save this scan"),
    "list_scan_sessions": ToolWords("List my scans", "List my scans"),
    "get_scan_session": ToolWords("Read a scan", "Show me that scan"),
    "search_decks": ToolWords("Search public decks", "Find public decks"),
    "list_collection": ToolWords("Read my binder", "What is in my binder?"),
    "propose_collection_changes": ToolWords("Propose binder changes", "Add these cards to my binder"),
    "get_summary": ToolWords("Daily or weekly summary", "What happened this week?"),
    "watch_card": ToolWords("Watch a card", "Watch this card's price"),
    "watch_deck": ToolWords("Watch a deck", "Watch this deck's price"),
    "unwatch": ToolWords("Stop watching", "Stop watching that"),
    "list_watchlist": ToolWords("Read my watchlist", "What is on my watchlist?"),
    "card_price_history": ToolWords("Card price history", "How has this card's price moved?"),
    "propose_deck_social": ToolWords("Propose a like, bookmark or follow", "Bookmark this deck"),
    "propose_comment": ToolWords("Propose a comment", "Comment on this deck"),
    "propose_create_folder": ToolWords("Propose a new folder", "Make me a folder"),
    "propose_collaborator": ToolWords("Propose a collaborator change", "Let someone edit my deck"),
    "propose_deck_help": ToolWords("Propose a deck help request", "Ask for help with this deck"),
    "propose_report": ToolWords("Propose a report to Archidekt", "Report this deck to Archidekt"),
    "propose_contest_entry": ToolWords("Propose a contest entry", "Enter this deck in the contest"),
    "scryfall_search": ToolWords("Search cards", "Find cards that…"),
    "scryfall_named": ToolWords("Look up a card", "Look up this card"),
    "scryfall_random": ToolWords("A random card", "Show me a random card"),
    "scryfall_price": ToolWords("A card's price", "What does this card cost?"),
    "scryfall_price_list": ToolWords("Prices of a list", "Price this list of cards"),
    "scryfall_card_text": ToolWords("A card's rules text", "What does this card do?"),
    "scryfall_rulings": ToolWords("A card's rulings", "Any rulings on this card?"),
    "edhrec_commander": ToolWords("EDHREC: a commander's page", "What goes in a deck for this commander?"),
    "edhrec_average_deck": ToolWords("EDHREC: the average deck", "Show the average deck for this commander"),
    "edhrec_combos": ToolWords("EDHREC: combos", "Which combos fit this commander?"),
    "edhrec_top_cards": ToolWords("EDHREC: top cards", "What are the top cards for this commander?"),
    "edhrec_recommendations": ToolWords("EDHREC: recommendations", "What should I add to my deck?"),
    "edhrec_salt": ToolWords("Most disliked cards (EDHREC)", "Which cards do people dislike most?"),
    "edhrec_precon_upgrade": ToolWords("EDHREC: precon upgrades", "How do I upgrade this precon?"),
    "format_archidekt": ToolWords("Format for Archidekt", "Put this list in Archidekt's format"),
    "validate_decklist": ToolWords("Check a deck list", "Is this deck list legal?"),
    "spellbook_combos": ToolWords("Combos in a deck", "Which combos are in my deck?"),
    "spellbook_card_combos": ToolWords("Combos with a card", "Which combos use this card?"),
    "rules_get": ToolWords("Read a rule", "What does rule 903 say?"),
    "rules_search": ToolWords("Search the rules", "Find the rule about…"),
    "precon_search": ToolWords("Find a precon", "Find the precon called…"),
    "precon_decklist": ToolWords("A precon's deck list", "What is in this precon?"),
    "precon_export": ToolWords("Export a precon", "Export this precon's list"),
    "goldfish_odds": ToolWords("Draw odds", "What are the odds I draw this by turn 3?"),
    "goldfish_annotate": ToolWords("Annotate a deck for the solo test", "Annotate my deck for the solo test"),
}

API_ROUTES: dict[str, str] = {
    "GET /me": "Who am I (API)",
    "GET /decks": "List my decks (API)",
    "GET /decks/{deck_id}": "Read a deck (API)",
    "GET /decks/{deck_id}/stats": "Deck statistics (API)",
    "GET /decks/{deck_id}/history": "Deck history (API)",
    "GET /compare": "Compare two decks (API)",
    "POST /decks/{deck_id}/edit": "Propose deck changes (API)",
    "POST /decks/{deck_id}/custom_cards": "Change custom cards in a deck (API)",
    "GET /saves/{save_id}": "Ask what became of a save (API)",
    "GET /proposals": "List my changes (API)",
    "POST /proposals": "Propose a change (API)",
    "GET /proposals/{pid}": "Read a change (API)",
    "POST /proposals/{pid}/apply": "Apply a change (API)",
    "POST /proposals/{pid}/reject": "Reject a change (API)",
    "GET /snapshots": "List snapshots (API)",
    "GET /snapshots/{sid}": "Read a snapshot (API)",
    "GET /reports": "List test reports (API)",
    "POST /reports": "Run a test report (API)",
    "GET /reports/{rid}": "Read a test report (API)",
    "GET /reports/{rid}/forge": "Read a report's Forge games (API)",
    "POST /reports/{rid}/forge/more": "Play more games (API)",
    "POST /reports/{rid}/forge/stop": "Stop a test (API)",
    "GET /reports/running": "Tests still going (API)",
    "DELETE /reports/{rid}": "Delete a test report (API)",
    "GET /activity": "My activity (API)",
    "GET /admin/overview": "Admin overview (API)",
    "GET /admin/users": "Admin users (API)",
    "GET /admin/metrics": "Admin metrics (API)",
    "POST /admin/users/{sub:path}": "Admin action on a member (API)",
}

ADMIN_ACTIONS: dict[str, str] = {
    "disable": "Account disabled",
    "enable": "Account turned back on",
    "revoke": "Assistants' access and sign-ins revoked",
    "unlink": "Archidekt unlinked by an admin",
    "delete_data": "Former member's data deleted",
}

CARD_KINDS: dict[str, str] = {"printings": "Card printings"}

ERRORS: dict[str, str] = {"server_error": "Server error"}

METRIC_KINDS: dict[str, str] = {
    "tool": "Tool calls",
    "error": "Errors",
    "api": "API calls",
    "admin": "Admin actions",
    "card": "Chat card loads",
}

PAGES: dict[str, str] = {
    "/": "Home",
    "/account": "Account",
    "/account/assistants": "Assistants",
    "/account/assistants/default": "Default for new assistants",
    "/account/assistants/{slug}": "An assistant's page",
    "/account/avatar": "Profile picture",
    "/account/details": "Account details",
    "/account/details/{section}": "A section of Account details",
    "/activity": "My activity",
    "/admin": "Admin, Overview",
    "/admin/activity": "Admin, Activity",
    "/admin/metrics": "Admin, Metrics",
    "/admin/models": "Admin, Card models",
    "/admin/scanner": "Admin, Card scanner",
    "/admin/scanner/miss/{mid}": "Admin, a missed picture",
    "/admin/settings": "Admin, Settings",
    "/admin/users": "Admin, Users",
    "/app": "Android app",
    "/app.webmanifest": "Details for the Home screen",
    "/app/mtg-assistant-gateway.apk": "Android app, download",
    "/app/notifications/stream": "Push notifications to phones",
    "/auth/callback": "Return from the sign-in service",
    "/authorize": "Connect an assistant",
    "/authorize/confirm": "Connect an assistant, Allow",
    "/binder": "Binder",
    "/binder/settings": "Price alert defaults",
    "/cards": "Cards",
    "/cards/data/{token}": "Pictures for a chat card",
    "/collection": "Archidekt collection",
    "/collection/export.csv": "Archidekt collection, export",
    "/collection/lists": "Archidekt lists",
    "/collection/snapshots/{snap_id}.csv": "Archidekt collection, a kept copy",
    "/collection/wants": "Pinned cards",
    "/data-deleted": "Data deleted",
    "/decks": "My decks",
    "/decks/new": "New deck",
    "/decks/new-package": "New package",
    "/decks/open": "Open a deck",
    "/decks/{deck_id}": "Deck",
    "/decks/{deck_id}/busy": "Deck, while it is saved",
    "/decks/{deck_id}/check": "Deck, check for changes",
    "/decks/{deck_id}/compare": "Deck, Compare",
    "/decks/{deck_id}/contest": "Deck, Enter a contest",
    "/decks/{deck_id}/delete": "Deck, Delete",
    "/decks/{deck_id}/delist": "Deck, Delist",
    "/decks/{deck_id}/edhplay.json": "Deck, for EDHPlay",
    "/decks/{deck_id}/edit": "Deck, Edit as text",
    "/decks/{deck_id}/export": "Deck, Export",
    "/decks/{deck_id}/export.archidekt.txt": "Deck, Export for Archidekt",
    "/decks/{deck_id}/export.arena.txt": "Deck, Export for Arena",
    "/decks/{deck_id}/export.csv": "Deck, Export as CSV",
    "/decks/{deck_id}/export.dek": "Deck, Export for Magic Online",
    "/decks/{deck_id}/export.json": "Deck, Export as JSON",
    "/decks/{deck_id}/export.pdf": "Deck, Export as PDF",
    "/decks/{deck_id}/export.txt": "Deck, Export as text",
    "/decks/{deck_id}/goldfish": "Deck, Goldfish",
    "/decks/{deck_id}/help": "Deck, Request help",
    "/decks/{deck_id}/lock": "Deck, Lock",
    "/decks/{deck_id}/made": "Deck, just made",
    "/decks/{deck_id}/package": "Deck, Add a package",
    "/decks/{deck_id}/registration": "Deck, Registration PDF",
    "/decks/{deck_id}/report-to-archidekt": "Deck, Report to Archidekt",
    "/decks/{deck_id}/settings": "Deck settings",
    "/decks/{deck_id}/withdraw": "Deck, Withdraw from a contest",
    "/folders": "Folders",
    "/forum": "Forum",
    "/forum/thread": "Forum, open a thread",
    "/forum/thread/{thread_id:path}": "Forum, a thread",
    "/forum/{group}/{section}": "Forum, a section",
    "/guide": "Guide",
    "/guide/search": "Guide, search",
    "/guide/{topic}": "Guide, a topic",
    "/history": "History",
    "/history/archidekt": "Archidekt's change log",
    "/history/models": "Card models",
    "/history/reports/{rid}": "Report",
    "/history/reports/{rid}/changes": "Report, changes since",
    "/history/reports/{rid}/export.html": "Report, HTML page",
    "/history/reports/{rid}/export.md": "Report, Markdown",
    "/history/reports/{rid}/head-to-head": "Report, Head-to-head",
    "/history/running": "Tests that are running",
    "/install": "Guided setup",
    "/install.md": "Guided setup as text",
    "/lists": "Lists",
    "/lists/{tab}": "Lists, a tab",
    "/login": "Sign in",
    "/login/app-return": "Sign in, back to the app",
    "/logout": "Sign out",
    "/notifications": "Alerts",
    "/notifications/open/{alert_id}": "Alerts, open one",
    "/precons": "Precons",
    "/proposals": "Proposals",
    "/proposals/applied/{bid}": "Proposals, applied together",
    "/proposals/{pid}": "Proposal",
    "/reports": "Reports",
    "/scan": "Scan cards",
    "/search": "Search decks",
    "/signed-out": "Signed out",
    "/skill": "Assistant skill",
    "/skill/mtg-gateway.zip": "Assistant skill, download",
    "/users/{username}": "Member page",
    "/watchlist": "Watchlist",
}

UNKNOWN = "(unknown)"
UNNAMED = "(unnamed)"


def tool_name(raw: str) -> str:
    if raw == UNKNOWN or raw == UNNAMED:
        return "Unknown tool"
    words = TOOLS.get(raw)
    return words.name if words else "Unknown tool"


def tool_ask(raw: str) -> str:
    words = TOOLS.get(raw)
    return words.ask if words else ""


def metric_label(kind: str, name: str) -> str:
    if kind == "tool":
        return tool_name(name)
    if kind == "error":
        if name in ERRORS:
            return ERRORS[name]
        return f"{tool_name(name)} failed" if name in TOOLS else "Unknown error"
    if kind == "api":
        return API_ROUTES.get(name, "Unknown API call")
    if kind == "admin":
        return ADMIN_ACTIONS.get(name, "Unknown admin action")
    if kind == "card":
        return CARD_KINDS.get(name, "Unknown card load")
    return METRIC_KINDS.get(kind, "Unknown")


def page_name(route: str) -> str:
    head, data, _rest = route.partition("/api/")
    if data:
        return f"{PAGES.get(head, 'Comments, likes and follows')} (data)"
    if route.startswith("/plugin/"):
        return "Assistant plugin"
    return PAGES.get(route, route)


def recorded_as(name: str) -> str:
    return f"Recorded as {name}"


__all__ = [
    "ADMIN_ACTIONS",
    "API_ROUTES",
    "CARD_KINDS",
    "ERRORS",
    "METRIC_KINDS",
    "PAGES",
    "TOOLS",
    "ToolWords",
    "metric_label",
    "page_name",
    "recorded_as",
    "tool_ask",
    "tool_name",
]
