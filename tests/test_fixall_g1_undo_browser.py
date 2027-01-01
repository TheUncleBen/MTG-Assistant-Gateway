from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_watchlist_undo_box_browser as kept
from .test_kept_watchlist_undo_box_browser import browser, undo  # noqa: F401


def test_the_undo_box_shows_the_padlock_and_says_the_lock_opens_by_itself(
    undo: Callable[..., Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hint = "<p class='muted small guard-hint'><svg class='i' viewBox='0 0 24 24'></svg> Locked</p></form>"
    monkeypatch.setattr(kept, "UNDO_CARD", kept.UNDO_CARD.replace("</form>", hint))
    page = undo()
    page.clock.pause_at(page.evaluate("Date.now()") + 1000)
    page.click("form[data-undo-box] button")
    page.locator(".mtgbox-scrim .acts button.primary").wait_for(state="attached")
    note = page.locator(".mtgbox-scrim #undo-lock")
    assert note.locator("svg").count() == 1
    assert note.inner_text().strip() == "Locked for a moment: it opens by itself."
