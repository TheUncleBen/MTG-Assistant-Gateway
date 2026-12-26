from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mtg_gateway.pages import TOO_BIG, limited_form

from .pins import pins

ROOT = Path(__file__).resolve().parents[1]
MADE_UP_KEY = "bWFkZS11cCBrZXkgZm9yIGEgdGVzdCwgMzIgYnl0ZXM="
SEALED_BY_CRYPTOGRAPHY_50_0_2 = (
    "gAAAAABrLxcJppklbCLgsEB3ogjS7YDPTf7exyW05KUBH_5lHIYB9M5JzqHyd9ZMBESnXPR_"
    "FPAkmCCkWhL3tj2Ae6gZ-34kF-Bl1kNcKp8mbXYLIpLk5g4="
)
LIMIT = 200_000


def test_a_token_sealed_by_the_released_version_still_opens() -> None:
    assert Fernet(MADE_UP_KEY).decrypt(SEALED_BY_CRYPTOGRAPHY_50_0_2) == b'{"refresh":"made-up"}'


async def _upload(request: Request) -> JSONResponse:
    form = await limited_form(request, LIMIT, max_files=1, max_fields=3)
    if form is TOO_BIG or form is None:
        return JSONResponse("too big" if form is TOO_BIG else "refused")
    sizes = {k: len(await v.read()) if hasattr(v, "read") else len(v) for k, v in form.multi_items()}
    return JSONResponse(sizes)


async def _send(**kw: object) -> object:
    app = Starlette(routes=[Route("/", _upload, methods=["POST"])])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://gw.test") as http:
        answer = await http.post("/", **kw)
    assert answer.status_code == 200
    return answer.json()


async def test_a_picture_form_is_read_up_to_the_gateways_own_limits() -> None:
    def picture(size: int) -> dict[str, object]:
        return {"files": {"picture": ("p.png", b"x" * size, "image/png")}, "data": {"csrf": "abc"}}

    overhead = len(httpx.Request("POST", "https://gw.test/", **picture(1)).read()) - 1
    largest = LIMIT - overhead
    assert await _send(**picture(largest)) == {"csrf": 3, "picture": largest}
    assert await _send(**picture(largest + 1)) == "too big"


@pytest.mark.parametrize(
    "form",
    [
        {"files": [("a", ("a", b"1")), ("b", ("b", b"2"))]},
        {"files": {"a": ("a", b"1")}, "data": {f"f{i}": "1" for i in range(4)}},
        {"content": b"--x\r\nbroken", "headers": {"content-type": "multipart/form-data; boundary=x"}},
        {"content": b"--x", "headers": {"content-type": "multipart/form-data"}},
    ],
    ids=["two files", "too many fields", "cut off", "no boundary"],
)
async def test_a_form_past_a_limit_or_broken_is_refused_and_never_an_error_page(form: dict) -> None:
    assert await _send(**form) in ("refused", {})


def test_backports_strenum_stays_on_the_last_release_that_declares_our_python() -> None:
    held = pins((ROOT / "constraints.txt").read_text(encoding="utf-8"))
    assert held["backports-strenum"] == "1.2.8", "1.3.1 declares Python below 3.11, so pip refuses it"


def test_the_notices_name_the_package_versions_that_are_installed() -> None:
    held = pins((ROOT / "constraints.txt").read_text(encoding="utf-8"))
    table = (ROOT / "docs/THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    named = dict(re.findall(r"^\| `([a-z]+)` \| ([\d.]+) \|", table, re.M))
    assert len(named) >= 7
    assert named == {name: held[name] for name in named}
