from __future__ import annotations

import pytest

from mtg_gateway import report_page

SAYS_NOT_SET_UP = "was not set up on this gateway"


@pytest.mark.parametrize(("research", "said"), [("running", False), (None, True)])
def test_nothing_is_said_about_forge_while_research_is_still_running(
    research: str | None, said: bool
) -> None:
    page = report_page.report_page_html({"report_id": "rep_1", "deck_id": "42", "research": research})
    assert (SAYS_NOT_SET_UP in page) is said
