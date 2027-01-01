from __future__ import annotations

import pytest

from .test_kept_theme_2_browser import BOX, _open, chromium, server
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import redrawn, reload_page

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

SIGNED_OUT = "/auth/callback?error=x"


def _bar(chromium, server: Server, *, width: int, big: bool, sid: str | None = None, path: str = "/account"):
    ctx, page = _open(chromium, server, path, width=width, sid=sid)
    if big:
        page.evaluate(ROOT_200)
    redrawn(page)
    return ctx, page


def test_at_large_text_the_top_bar_is_as_tall_as_the_button_it_holds(chromium, server: Server) -> None:
    ctx, page = _bar(chromium, server, width=1920, big=True, sid="", path=SIGNED_OUT)
    try:
        bar, button = page.evaluate(BOX, ".topbar"), page.evaluate(BOX, ".topbar .signin")
    finally:
        ctx.close()
    assert button["height"] > 60, button
    assert bar["top"] <= button["top"] and button["bottom"] <= bar["bottom"], (bar, button)


def test_the_signed_out_sign_in_is_plain_and_the_pages_own_button_is_the_orange_one(
    chromium, server: Server
) -> None:
    ctx, page = _bar(chromium, server, width=1280, big=False, sid="", path=SIGNED_OUT)
    try:
        got = page.evaluate(
            """() => {
              const probe = document.createElement('span');
              probe.style.color = 'var(--orange)';
              document.body.append(probe);
              const orange = getComputedStyle(probe).color;
              const filled = [...document.querySelectorAll('a, button')]
                .filter(e => e.getClientRects().length && getComputedStyle(e).backgroundColor === orange)
                .filter(e => !e.matches('.skip'));
              return {shown: !!document.querySelector('.topbar .signin').getClientRects().length,
                      top: filled.filter(e => e.closest('.topbar')).length,
                      page: filled.filter(e => e.closest('main')).length};
            }"""
        )
    finally:
        ctx.close()
    assert got["shown"] and got["top"] == 0 and got["page"] >= 1, got


def test_on_a_narrow_phone_at_large_text_the_sign_in_padding_gives_way_beside_the_brand_mark(
    chromium, server: Server
) -> None:
    got = []
    for width in (1920, 320):
        ctx, page = _bar(chromium, server, width=width, big=True, sid="", path=SIGNED_OUT)
        try:
            pad = page.evaluate(
                "() => parseFloat(getComputedStyle(document.querySelector('.topbar .signin')).paddingLeft)"
            )
            got.append(
                (pad, page.evaluate(BOX, ".topbar .brand .mark"), page.evaluate(BOX, ".topbar .signin"))
            )
        finally:
            ctx.close()
    (wide, _, _), (narrow, mark, button) = got
    assert 8 <= narrow <= wide * 0.6, (wide, narrow)
    assert mark["width"] > 40 and mark["right"] <= button["left"], (mark, button)


def test_the_top_bars_picture_logo_and_count_grow_with_the_text(chromium, server: Server) -> None:
    ctx, page = _bar(chromium, server, width=390, big=False)
    sizes = []
    try:
        page.route("**/notifications/count*", lambda route: route.abort())
        reload_page(page)
        redrawn(page)
        page.evaluate(
            """() => {
              document.querySelector('.topbar .icon-btn.acct').innerHTML =
                "<img class='av' alt='' src='/static/gateway-icon-64.png'>";
              const n = document.querySelector('.topbar .bell .n');
              n.hidden = false;
              n.textContent = '15';
            }"""
        )
        for big in (False, True):
            if big:
                page.evaluate(ROOT_200)
                redrawn(page)
            sizes.append(
                [page.evaluate(BOX, f".topbar {s}")["height"] for s in ("img.av", ".brand .mark", ".bell .n")]
            )
    finally:
        ctx.close()
    assert all(big >= small * 1.8 > 0 for small, big in zip(*sizes, strict=True)), sizes


def test_the_account_button_holds_its_grown_picture_clear_of_the_bell(chromium, server: Server) -> None:
    ctx, page = _bar(chromium, server, width=390, big=False)
    try:
        page.evaluate(
            """() => { document.querySelector('.topbar .icon-btn.acct').innerHTML =
              "<img class='av' alt='' src='/static/gateway-icon-64.png'>"; }"""
        )
        page.evaluate(ROOT_200)
        redrawn(page)
        picture, button, bell = (
            page.evaluate(BOX, s) for s in (".topbar .acct img.av", ".topbar .icon-btn.acct", ".topbar .bell")
        )
    finally:
        ctx.close()
    assert picture["width"] >= 55 and bell["width"] >= 40, (picture, bell)
    assert button["left"] <= picture["left"] and picture["right"] <= button["right"], (picture, button)
    assert picture["left"] >= bell["right"] or picture["right"] <= bell["left"], (picture, bell)
