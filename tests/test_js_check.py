from __future__ import annotations

import json

from . import js_check as J


def test_scripts_are_found_in_every_kind_of_file() -> None:
    for path, src in J.PLANTED.items():
        assert J.pieces_of(path, src), path


def test_a_page_gives_its_scripts_with_their_lines() -> None:
    page = "<p>\n</p>\n<script>\nlet a = 1;\n</script><script type='application/json'>{}</script>"
    (one,) = J.pieces_of("x.html", page)
    assert (one.first, one.text.strip(), one.whole) == (3, "let a = 1;", True)


def test_a_card_is_read_together_with_the_shared_bridge() -> None:
    (one,) = J.pieces_of("card.html", "<script>/*@BRIDGE@*/ run();</script>")
    assert "run();" in one.text and one.tail == (J.ROOT / J.BRIDGE).read_text(encoding="utf-8")


def test_python_strings_are_joined_as_the_code_joins_them() -> None:
    src = (
        'A = "const a = () => 1;"\n'
        'B = "() => {" + A + f" return a({x}); }}"\n'
        'C = "const s = \'@N@\'; window.s = s;".replace("@N@", "n")\n'
    )
    assert [p.text for p in J.pieces_of("x.py", src)] == [
        "() => {const a = () => 1; return a(0); }",
        "const s = 'n'; window.s = s;",
    ]


def test_kotlin_templates_are_filled_in() -> None:
    (one,) = J.pieces_of("x.kt", 'val a = "b"\nval JS = "window.x = $LIMIT + ${f("{}")};"')
    assert one.first == 2 and one.text.startswith("window.x = 0 + ")


def test_every_script_file_is_checked() -> None:
    paths = {p.path for p in J.pieces()}
    scripts = {p for p in J.tracked() if p.endswith(".js") and not p.startswith("tests/js/")}
    assert scripts - paths == {J.BRIDGE}
    assert any(p.endswith(".kt") for p in paths) and any(p.endswith("theme.py") for p in paths)


def test_the_checker_is_pinned() -> None:
    package = json.loads((J.HERE / "package.json").read_text(encoding="utf-8"))
    wanted = package.get("devDependencies") or package["dependencies"]
    assert wanted and all(v[0].isdigit() for v in wanted.values())
    lock = json.loads((J.HERE / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    assert all(v.get("integrity") for k, v in lock.items() if k)
