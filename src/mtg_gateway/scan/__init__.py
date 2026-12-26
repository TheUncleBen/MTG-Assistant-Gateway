from __future__ import annotations

from typing import TYPE_CHECKING

from .art import ArtIndex, ArtSettings
from .bulk import PrintingsCopy
from .picture import PictureIndex
from .routes import add_scan_routes
from .scryfall import ScryfallClient
from .service import ScanService, ScanThresholds
from .store import ScanStore
from .tools import add_scan_tools

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from ..app import AppState

__all__ = ["ArtIndex", "ScanService", "ScanStore", "ScryfallClient", "add_scan"]


def add_scan(server: MCPServer, state: AppState, *, scryfall: ScryfallClient | None = None) -> ScanService:
    st = state.settings
    client = scryfall or ScryfallClient(
        user_agent=st.archidekt_user_agent,
        lookup_interval=getattr(st, "scryfall_lookup_interval", 0.5),
    )
    art = ArtIndex(
        state.db,
        client,
        ArtSettings(
            enabled=getattr(st, "scan_art_enabled", True),
            max_distance=getattr(st, "scan_art_max_distance", 380),
            min_margin=getattr(st, "scan_art_min_margin", 40),
            max_printings=getattr(st, "scan_art_max_printings", 250),
            image_interval=getattr(st, "scan_art_image_interval", 0.1),
            images_per_hour=getattr(st, "scan_art_images_per_hour", 1500),
            max_galleries=getattr(st, "scan_art_max_galleries", 500),
            gallery_idle_days=getattr(st, "scan_art_gallery_idle_days", 180),
        ),
    )
    service = ScanService(
        state.db,
        client,
        art_matcher=art.match,
        thresholds=ScanThresholds(
            fuzzy_min_similarity=getattr(st, "scan_fuzzy_min_similarity", 0.65),
            fuzzy_confident_similarity=getattr(st, "scan_fuzzy_confident_similarity", 0.8),
            ambiguity_margin=getattr(st, "scan_ambiguity_margin", 0.05),
            auto_add_confidence=getattr(st, "scan_auto_add_confidence", 80.0),
            foil_star_ink_ratio=getattr(st, "scan_foil_star_ink_ratio", 0.09),
            glare_ratio=getattr(st, "scan_glare_ratio", 0.08),
            min_ocr_confidence=getattr(st, "scan_min_ocr_confidence", 50.0),
        ),
    )
    service.art = art
    data_dir = getattr(st, "data_dir", None)
    if data_dir is not None:
        live = getattr(getattr(state, "decks", None), "live", None)
        enabled = (lambda: bool(live.get("printings_copy"))) if live is not None else None
        service.copy = PrintingsCopy(data_dir, lambda: service.scryfall, enabled)
        if live is not None:
            live.on_change.append(service.copy.setting_changed)
        copy = service.copy
        service.pictures = PictureIndex(
            data_dir,
            copy,
            enabled=lambda: bool(getattr(st, "scan_art_enabled", True)) and copy.enabled,
            user_agent=st.archidekt_user_agent,
        )
    state.scan = service
    state.decks.guessed_names = service.guessed_names
    state.decks.known_cards = service.are_cards
    state.decks.suggest_cards = service.did_you_mean
    state.decks.card_collection = lambda idents: service.scryfall.collection(idents)
    add_scan_tools(server, service, links=getattr(state, "cards", None), public_url=st.public_url)
    add_scan_routes(server, state, service)
    return service
