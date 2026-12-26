from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from .test_scan_browser import _chromium_path
from .waits import open_page, poll

pytest.importorskip("playwright")

ROOT = Path(__file__).resolve().parent.parent
NATIVE = """window.MtgNative = {
  openCamera: () => { location.href = '/scan'; }, reload: () => { location.href = '/'; },
  changeGateway: () => { document.title = 'changed'; } };"""


@pytest.fixture
def phone(tmp_path: Path):
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost"]
        + ["-keyout", str(key), "-out", str(cert)],
        check=True,
        capture_output=True,
    )
    gateway = subprocess.Popen(
        [sys.executable, str(ROOT / "android/scripts/push_test_gateway.py"), str(cert), str(key), str(port)],
        env={
            **os.environ,
            "PUSH_TEST_KEY": "mtg-PushTestKeyAbCdEfGhIjK",
            "PUSH_TEST_STATIC": str(ROOT / "src/mtg_gateway/static"),
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert "test gateway on" in gateway.stdout.readline()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            ctx = browser.new_context(ignore_https_errors=True, base_url=f"https://localhost:{port}")
            ctx.add_init_script(NATIVE)
            page = ctx.new_page()
            open_page(page, "/")
            yield page
            browser.close()
    finally:
        gateway.terminate()
        gateway.wait(10)


def _state(page) -> dict:
    return json.loads(page.request.get("/control/state").text())


def _until(page, right) -> dict:
    poll(page, lambda: right(_state(page)))
    return _state(page)


def test_the_test_page_tells_which_key_it_got_and_how_many(phone) -> None:
    assert _state(phone)["keys"] == 0
    phone.keyboard.press("a")
    first = _until(phone, lambda s: s["keys"] == 1)
    assert first["keys"] == 1 and first["key"].startswith("key=a&code=KeyA&"), first
    phone.evaluate(
        "() => document.body.dispatchEvent("
        "new KeyboardEvent('keydown', { key: 'BrowserRefresh', bubbles: true }))"
    )
    second = _until(phone, lambda s: s["keys"] == 2)
    assert second["keys"] == 2 and second["key"].startswith("key=BrowserRefresh&"), second


def test_every_button_the_push_test_taps_is_on_the_test_page_and_works(phone) -> None:
    script = (ROOT / "android/scripts/push-test.sh").read_text(encoding="utf-8")
    tapped = re.findall(r'^menu "([^"]+)"', script, re.M)
    assert tapped == ["Reload", "Scan cards", "Change gateway"]
    before = _state(phone)["pages"]["/"]
    phone.get_by_role("button", name="Reload", exact=True).click()
    assert _until(phone, lambda s: s["pages"]["/"] == before + 1)["pages"]["/"] == before + 1
    phone.get_by_role("button", name="Change gateway", exact=True).click()
    assert phone.title() == "changed"
    phone.get_by_role("button", name="Scan cards", exact=True).click()
    assert _until(phone, lambda s: s["pages"].get("/scan"))["pages"]["/scan"] == 1
