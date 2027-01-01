from __future__ import annotations

import pytest

from .conftest import COLLECTION, Stack, stack_with
from .test_binder_release3 import _copies, _poll
from .test_browse_collection import linked

stack_options = stack_with(COLLECTION)


@pytest.mark.parametrize("cut", [1, 0])
async def test_a_list_with_one_printing_in_two_categories_adds_every_copy(stack: Stack, cut: int) -> None:
    b = await linked(stack)
    try:
        before = _copies(stack)
        lines = ["1 Sol Ring (cmr) 472 [Ramp]", "2 Sol Ring (cmr) 472 [Artifact]"][: 2 - cut]
        csrf = await b.csrf("/collection")
        r = await b.http.post(
            "/collection", data={"csrf": csrf, "action": "import", "text": "\n".join(lines)}
        )
        jid = r.headers["location"].split("import=", 1)[1]
        done = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"))
        assert done["state"] == "done", done
        assert _copies(stack) - before == (1 if cut else 3)
    finally:
        await b.aclose()
