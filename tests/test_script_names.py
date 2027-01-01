import re
from collections import Counter
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"


def names_twice(code: str) -> list[str]:
    twice: list[str] = []
    for part in re.split(r"^(?=\S)", code, flags=re.M):
        names = re.findall(r"^  function ([\w$]+)", part, re.M)
        for line in re.findall(r"^  (?:var|let|const) (.+)", part, re.M):
            flat = re.sub(r""""[^"]*"|'[^']*'|/(?![*/ ])[^/]+/""", "0", line)
            while (inner := re.sub(r"\([^()]*\)|\[[^][]*\]|\{[^{}]*\}", "", flat)) != flat:
                flat = inner
            names += re.findall(r"(?:^|, )([\w$]+)", re.split(r"[({[;]", flat)[0])
        twice += [name for name, count in Counter(names).items() if count > 1]
    return twice


def test_a_name_declared_twice_is_found() -> None:
    own_name = "(function () {\n  var list = 1;\n  function a() {\n    var list = 2;\n  }\n})();\n"
    assert names_twice(own_name + own_name) == []
    assert names_twice(own_name.replace("})", "  var list = 3;\n})")) == ["list"]
    assert names_twice(own_name.replace("})", "  var box = f(1, two), list;\n})")) == ["list"]


@pytest.mark.parametrize("script", sorted(STATIC.glob("*.js")), ids=lambda p: p.name)
def test_a_script_declares_each_shared_name_once(script: Path) -> None:
    assert names_twice(script.read_text(encoding="utf-8")) == []
