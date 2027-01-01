from __future__ import annotations

import http.client
import importlib.util
import io
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fetch_ocr_assets.py"
URL = "https://example.test/asset"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, list[int]]:
    spec = importlib.util.spec_from_file_location("fetch_ocr_assets_again", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    waited: list[int] = []
    monkeypatch.setattr(module.time, "sleep", waited.append)
    return module, waited


def _answers(monkeypatch: pytest.MonkeyPatch, module: ModuleType, *answers: object) -> list[str]:
    left = list(answers)
    asked: list[str] = []

    def urlopen(req, timeout):
        asked.append(req.full_url)
        answer = left.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(module.urllib.request, "urlopen", urlopen)
    return asked


def _refused(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, "no", Message(), None)


@pytest.mark.parametrize(
    "fault", [_refused(503), urllib.error.URLError("reset"), http.client.IncompleteRead(b"")], ids=repr
)
def test_a_busy_server_is_asked_again(script, monkeypatch, fault) -> None:
    module, waited = script
    asked = _answers(monkeypatch, module, fault, b"file")
    assert module.fetch(URL) == b"file"
    assert asked == [URL, URL]
    assert waited == [5]


def test_a_server_that_stays_busy_ends_the_download(script, monkeypatch) -> None:
    module, waited = script
    asked = _answers(monkeypatch, module, *[_refused(503) for _ in range(4)])
    with pytest.raises(urllib.error.HTTPError):
        module.fetch(URL)
    assert len(asked) == 4
    assert waited == [5, 15, 45]


def test_a_missing_file_is_not_asked_for_again(script, monkeypatch) -> None:
    module, waited = script
    asked = _answers(monkeypatch, module, _refused(404))
    with pytest.raises(urllib.error.HTTPError):
        module.fetch(URL)
    assert len(asked) == 1
    assert waited == []
