from __future__ import annotations

PREVIEW = ".mtgbox.addbox-preview"


def add_card(page, name: str, *, category: str | None = None) -> None:
    box = page.locator("#quick")
    box.fill(name)
    box.press("Enter")
    preview = page.locator(PREVIEW)
    preview.wait_for(timeout=8000)
    if category is not None:
        page.locator("#ap-cat").select_option(category)
    preview.locator("button", has_text="Add to deck").click()
    page.wait_for_function("() => !document.querySelector('.mtgbox.addbox-preview')", timeout=5000)
