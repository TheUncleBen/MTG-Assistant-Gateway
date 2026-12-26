from __future__ import annotations

from .conftest import Stack, stack_with
from .test_companion import COMPANION, NAV, linked_browser

stack_options = stack_with(COMPANION)


async def test_the_assistant_pages_carry_the_tabs_name(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        for path, part in (("/proposals", "Proposals"), ("/history", "History"), ("/reports", "Reports")):
            page = (await b.http.get(path, headers=NAV)).text
            assert f"<title>Assistant: {part} · " in page, path
            assert "<div class='ui-head'><h1>Assistant</h1></div>" in page, path
            assert f"<a href='{path}' aria-current=page>{part}" in page, path
            for other in ("Proposals", "History", "Reports"):
                assert f">{other}</a>" in page or f">{other}<" in page, (path, other)
    finally:
        await b.aclose()
