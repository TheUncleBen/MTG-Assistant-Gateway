from __future__ import annotations

import base64
from pathlib import Path

import pytest

from .test_scan_browser import _chromium_path, _perspective_coeffs, card_photo, server  # noqa: F401
from .waits import open_page

pytest.importorskip("playwright")

WOOD = (176, 146, 108)


def card_corners(cx: float, cy: float, cw: float, turn: float = 0.0) -> list[tuple[float, float]]:
    ch = cw * 88 / 63
    x0, y0, d = cx - cw / 2, cy - ch / 2, turn * cw
    return [(x0 + d, y0), (x0 + cw + d, y0 + d), (x0 + cw - d, y0 + ch), (x0 - d, y0 + ch - d)]


def sideways_corners(
    cx: float, cy: float, cw: float, left: bool, tilt: float = 0.03
) -> list[tuple[float, float]]:
    import math

    ch = cw * 88 / 63
    x0, y0 = cx - ch / 2, cy - cw / 2
    tl, tr, br, bl = (x0, y0), (x0 + ch, y0), (x0 + ch, y0 + cw), (x0, y0 + cw)
    own = [bl, tl, tr, br] if left else [tr, br, bl, tl]
    c, s = math.cos(tilt), math.sin(tilt)
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in own]


def scene(card: Path, out: Path, size: tuple[int, int], corners: list[tuple[float, float]]) -> None:
    from PIL import Image

    w, h = size
    src = Image.open(card)
    src = src.crop((20, 20, src.width - 20, src.height - 20))
    coeffs = _perspective_coeffs(
        list(corners),
        [
            (0.0, 0.0),
            (float(src.width), 0.0),
            (float(src.width), float(src.height)),
            (0.0, float(src.height)),
        ],
    )
    warped = src.convert("RGBA").transform(
        (w, h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC
    )
    table = Image.new("RGBA", (w, h), WOOD + (255,))
    table.alpha_composite(warped)
    table.convert("RGB").save(out, "JPEG", quality=88)


FLATTEN = """async ([b64, guide]) => {
  const bin = atob(b64), a = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([a], {type: 'image/jpeg'}));
  const img = await new Promise((res, rej) => {
    const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = url; });
  const k = Math.min(1, 2400 / Math.max(img.naturalWidth, img.naturalHeight));
  const c = document.createElement('canvas');
  c.width = Math.round(img.naturalWidth * k); c.height = Math.round(img.naturalHeight * k);
  c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
  const g = guide && {x: guide[0] * c.width, y: guide[1] * c.height,
                      w: guide[2] * c.width, h: guide[3] * c.height};
  const flat = window.__scan.flattenCard(c, g || null);
  return {k, corners: flat ? flat.corners : null};
}"""

INK = """(url) => new Promise((res) => { const i = new Image(); i.onload = () => {
  const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
  const x = c.getContext('2d'); x.drawImage(i, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data; let dark = 0;
  for (let p = 0; p < d.length; p += 4) if (d[p] < 100) dark++;
  res(dark / (d.length / 4)); }; i.src = url; })"""


def _open(p, exe, srv, sid):
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": srv.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_page(page, f"{srv.base}/scan", idle=False)
    page.wait_for_function("() => window.__scan && window.__scan.flattenCard && window.ScanGeometry")
    page.evaluate(
        """() => { window.__strips = [];
             window.__scanOcrOverride = async (c, kind) => {
               window.__strips.push([kind, c.toDataURL('image/png')]);
               return kind === 'info' ? {text: '', confidence: 0, words: []}
                 : {text: 'Sol Ring', confidence: 95, words: []}; }; }"""
    )
    return browser, page, errors


def settle(page) -> None:
    page.wait_for_function(
        "() => ['ready', 'missing', 'failed'].includes(window.__scan.state.ocrState)", timeout=60_000
    )


def _exe() -> str | None:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


PHOTOS = {
    "portrait-12mp-third": ((3000, 4000), (0.5, 0.5), 0.33, 0.02),
    "portrait-12mp-off-centre": ((3000, 4000), (0.42, 0.56), 0.45, -0.03),
    "landscape-12mp-third": ((4000, 3000), (0.55, 0.48), 0.30, 0.02),
}


@pytest.mark.parametrize("name", list(PHOTOS))
def test_a_photo_with_the_card_in_part_of_the_picture_is_read_from_the_card(
    server,  # noqa: F811
    tmp_path: Path,
    name: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    (w, h), (fx, fy), fw, turn = PHOTOS[name]
    card = tmp_path / "card.jpg"
    card_photo(card, "Sol Ring")
    photo = tmp_path / f"{name}.jpg"
    corners = card_corners(w * fx, h * fy, w * fw, turn)
    scene(card, photo, (w, h), corners)
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        got = page.evaluate(FLATTEN, [base64.b64encode(photo.read_bytes()).decode(), None])
        assert got["corners"], "no card outline found in " + name
        tol = 0.02 * w * fw * got["k"]
        for (ex, ey), c in zip(corners, got["corners"], strict=True):
            assert abs(ex * got["k"] - c["x"]) < tol and abs(ey * got["k"] - c["y"]) < tol, (corners, got)
        page.set_input_files("#photo-file", str(photo))
        page.wait_for_function("() => window.__scan.state.pending", timeout=60_000)
        ocr = page.evaluate("() => window.__scan.state.pending.ocr")
        assert ocr["flattened"] is True, ocr
        strips = page.evaluate("() => window.__strips")
        title = next(url for kind, url in strips if kind == "title")
        ink = page.evaluate(INK, title)
        assert 0.03 < ink < 0.5, ink
        assert errors == []
        browser.close()


SIDEWAYS = {
    "portrait-turned-left": ((3000, 4000), (0.5, 0.5), 0.42, True),
    "portrait-turned-right": ((3000, 4000), (0.48, 0.55), 0.38, False),
    "landscape-turned-right": ((4000, 3000), (0.5, 0.5), 0.55, False),
}


@pytest.mark.parametrize("name", list(SIDEWAYS))
def test_a_card_lying_sideways_gets_an_outline(server, tmp_path: Path, name: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _exe()
    (w, h), (fx, fy), fh, left = SIDEWAYS[name]
    card = tmp_path / "card.jpg"
    card_photo(card, "Sol Ring")
    photo = tmp_path / f"{name}.jpg"
    corners = sideways_corners(w * fx, h * fy, h * fh, left)
    scene(card, photo, (w, h), corners)
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        got = page.evaluate(
            FLATTEN.replace(
                "return {k, corners: flat ? flat.corners : null};",
                "return {k, corners: flat ? flat.corners : null, sideways: flat && flat.sideways,"
                " size: flat && [flat.canvas.width, flat.canvas.height]};",
            ),
            [base64.b64encode(photo.read_bytes()).decode(), None],
        )
        assert got["corners"], "no card outline found in " + name
        assert got["sideways"] is True and got["size"] == [1008, 1408], got
        tol = 0.02 * h * fh * got["k"]
        for ex, ey in corners:
            near = min(abs(ex * got["k"] - c["x"]) + abs(ey * got["k"] - c["y"]) for c in got["corners"])
            assert near < 2 * tol, (corners, got)
        page.set_input_files("#photo-file", str(photo))
        page.wait_for_function("() => window.__scan.state.pending", timeout=60_000)
        assert page.evaluate("() => window.__scan.state.pending.ocr.flattened") is True
        assert errors == []
        browser.close()


def test_no_outline_where_there_is_no_card(server, tmp_path: Path) -> None:  # noqa: F811
    from PIL import Image, ImageFilter
    from playwright.sync_api import sync_playwright

    exe = _exe()
    plain = tmp_path / "plain.jpg"
    Image.new("RGB", (3000, 4000), WOOD).save(plain, "JPEG", quality=85)
    grain = tmp_path / "grain.jpg"
    noise = Image.effect_noise((750, 1000), 60).filter(ImageFilter.GaussianBlur(1.2)).resize((3000, 4000))
    Image.merge("RGB", (noise, noise, noise)).save(grain, "JPEG", quality=85)
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        for pic in (plain, grain):
            got = page.evaluate(FLATTEN, [base64.b64encode(pic.read_bytes()).decode(), None])
            assert got["corners"] is None, (pic.name, got)
        assert errors == []
        browser.close()


def test_a_shot_with_the_card_smaller_than_the_dashed_box_still_finds_it(server, tmp_path: Path) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _exe()
    w, h = 1536, 2048
    guide = [0.245, 0.232, 0.51, 0.536]
    card = tmp_path / "card.jpg"
    card_photo(card, "Sol Ring")
    photo = tmp_path / "held-back.jpg"
    gx, gy, gw, gh = guide[0] * w, guide[1] * h, guide[2] * w, guide[3] * h
    corners = card_corners(gx + gw / 2, gy + gh / 2, gw * 0.5, 0.02)
    scene(card, photo, (w, h), corners)
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        got = page.evaluate(FLATTEN, [base64.b64encode(photo.read_bytes()).decode(), guide])
        assert got["corners"], "card inside the box not found"
        tol = 0.02 * gw * 0.5
        for (ex, ey), c in zip(corners, got["corners"], strict=True):
            assert abs(ex - c["x"]) < tol and abs(ey - c["y"]) < tol, (corners, got)
        assert errors == []
        browser.close()


def test_a_picture_the_browser_cannot_open_says_why(server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _exe()
    sid = server.sign_in()
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + bytes(64)
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        settle(page)
        page.evaluate("() => { document.querySelector('#cam-status').textContent = ''; }")
        page.set_input_files(
            "#photo-file", files=[{"name": "IMG_0001.HEIC", "mimeType": "image/heic", "buffer": heic}]
        )
        status = page.locator("#cam-status")
        page.wait_for_function(
            "() => /photo|picture/i.test(document.querySelector('#cam-status').textContent)"
        )
        text = status.text_content() or ""
        assert "HEIC" in text and "JPEG" in text, text
        assert errors == []
        browser.close()


def test_a_failed_read_says_which_step_failed(server, tmp_path: Path) -> None:  # noqa: F811
    from PIL import Image
    from playwright.sync_api import sync_playwright

    exe = _exe()
    card = tmp_path / "card.jpg"
    card_photo(card, "Sol Ring")
    photo = tmp_path / "card-on-table.jpg"
    scene(card, photo, (3000, 4000), card_corners(1500, 2000, 1200, 0.02))
    table = tmp_path / "table.jpg"
    Image.new("RGB", (3000, 4000), WOOD).save(table, "JPEG", quality=85)
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        settle(page)
        page.evaluate(
            "() => { window.__scanOcrOverride = async () => ({text: '', confidence: 0, words: []}); }"
        )
        said = []
        for pic in (table, photo):
            page.evaluate("() => { document.querySelector('#cam-status').textContent = ''; }")
            page.set_input_files("#photo-file", str(pic))
            page.wait_for_function(
                "() => /^(Could not|Found)/.test(document.querySelector('#cam-status').textContent)"
            )
            said.append(page.locator("#cam-status").text_content() or "")
        assert said[0].startswith("Could not find the card’s edges"), said
        assert "plain background" in said[0], said
        assert "a light one for a black-bordered card" in said[0], said
        assert said[1].startswith("Found the card but could not read its name"), said
        assert errors == []
        browser.close()


def test_the_info_strip_holds_both_lines_whole(server, tmp_path: Path) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    from .test_scan_browser import skewed_photo

    exe = _exe()
    card = tmp_path / "card.jpg"
    card_photo(card, "Sol Ring", ("0021 U", "FRC • EN"))
    photo = tmp_path / "on-table.jpg"
    skewed_photo(photo, card, [(300, 220), (1130, 300), (1060, 1620), (230, 1520)])
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _open(p, exe, server, sid)
        page.set_input_files("#photo-file", str(photo))
        page.wait_for_function("() => window.__scan.state.pending", timeout=60_000)
        assert page.evaluate("() => window.__scan.state.pending.ocr.flattened") is True
        info = page.evaluate("() => window.__strips.filter(([k]) => k === 'info').map(([, u]) => u)[0]")
        cut = page.evaluate(
            """(url) => new Promise((res) => { const i = new Image(); i.onload = () => {
              const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
              const x = c.getContext('2d'); x.drawImage(i, 0, 0);
              const rows = Math.max(2, Math.round(i.height * 0.06));
              const d = x.getImageData(0, i.height - rows, i.width, rows).data; let dark = 0;
              for (let p = 0; p < d.length; p += 4) if (d[p] < 100) dark++;
              res(dark); }; i.src = url; })""",
            info,
        )
        assert cut == 0, f"{cut} ink pixels on the strip's bottom edge"
        assert errors == []
        browser.close()
