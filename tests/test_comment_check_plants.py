from __future__ import annotations

from pathlib import Path

import pytest

from tests import comment_scan as cs

WORKFLOW = "jobs:\n  a:\n    steps:\n"
SCRIPT_STEP = WORKFLOW + "      - uses: actions/github-script@v8\n        with:\n          script: |\n"

EARLIER = {
    "python line": ("src/a.py", "x = 1  # planted\n"),
    "python docstring": ("src/a.py", "def f():\n    'planted'\n    return 1\n"),
    "script line": ("src/a.js", "var a = 1; // planted\n"),
    "script block": ("src/a.js", "/* planted */\nvar a = 1;\n"),
    "style in a string": ("src/a.py", 'CSS = ".a{color:red} /* planted */"\n'),
    "script in a string": ("src/a.py", 'JS = "const a = 1; // planted\\n"\n'),
    "workflow own line": (".github/workflows/a.yml", "# planted\njobs:\n"),
    "workflow trailing": (".github/workflows/a.yml", "jobs:\n  a:\n    timeout-minutes: 5  # planted\n"),
    "workflow run block": (".github/workflows/a.yml", WORKFLOW + "      - run: |\n          # planted\n"),
    "image file": ("docker/x/Dockerfile", "FROM scratch\n# planted\n"),
    "kotlin line": ("android/A.kt", "val a = 1 // planted\n"),
    "kotlin block": ("android/A.kt", "/* planted */\nval a = 1\n"),
    "style file": ("src/a.css", ".a{color:red} /* planted */\n"),
    "page": ("src/a.html", "<p>a</p><!-- planted -->\n"),
    "script in a page": ("src/a.html", "<script>var a = 1; // planted\n</script>\n"),
    "xml": ("android/a.xml", "<a/><!-- planted -->\n"),
    "shell": ("scripts/a.sh", "#!/bin/sh\necho hi # planted\n"),
    "proxy settings": ("tests/e2e/edge/a.conf", "# planted\nserver {}\n"),
}

MISSED = {
    "1 style string, comment and empty rule": ("src/a.py", 'CSS = "/* planted */\\n.a{}"\n'),
    "2 style in an f-string": ("src/a.py", 'CSS = f"/* planted */ .a{{width:{w}px}}"\n'),
    "2 note that spans a value": ("src/a.py", 'CSS = f"/* planted {w} */ .a{{}}"\n'),
    "3 script string without a keyword": ("src/a.py", 'JS = "go(); // planted"\n'),
    "4 style in a test": ("tests/a.py", 'CSS = "/* planted */ .a{color:red}"\n'),
    "4 script in a test": ("tests/a.py", 'JS = "const a = 1; // planted"\n'),
    "4 page in a test": ("tests/a.py", 'PAGE = "<p>a</p><!-- planted -->"\n'),
    "4 style in a tool": ("scripts/a.py", 'CSS = "/* planted */ .a{color:red}"\n'),
    "4 script in a tool": ("scripts/a.py", 'JS = "go(); // planted"\n'),
    "4 page in a tool": ("scripts/a.py", 'PAGE = b"<!-- planted --><p>a</p>"\n'),
    "5 workflow script line": (".github/workflows/a.yml", SCRIPT_STEP + "            go(); // planted\n"),
    "5 workflow script block": (".github/workflows/a.yml", SCRIPT_STEP + "            /* planted */\n"),
    "5 script, then another step": (
        ".github/workflows/a.yml",
        SCRIPT_STEP + "            go(); // planted\n      - run: echo hi\n",
    ),
    "6 build settings": ("android/gradle.properties", "# planted\na.b=c\n"),
    "6 shrinker rules": ("android/app/proguard-rules.pro", "# planted\n-keep class a\n"),
    "4 note that opens with a comma": ("src/a.py", 'CSS = "/*, planted */"\n'),
    "4 note that opens with a quoted word": ("src/a.py", "CSS = \"a/*'planted' */\"\n"),
    "4 marker with words added": ("tests/a.py", 'PAGE = "<!-- uploaded-picture-mapping planted -->"\n'),
    "5 script on one line": (".github/workflows/a.yml", SCRIPT_STEP[:-2] + '"go(); // planted"\n'),
    "6 shrinker rule with a note": ("android/app/a.pro", "-keep class a # planted\n"),
    "7 script in a one-line kotlin string": ("android/A.kt", 'val js = "go(); // planted"\n'),
    "7 kotlin string with quotes inside": ("android/A.kt", 'val js = "q(\\"a\\").go(); // planted"\n'),
    "5 one-line script after a block": (
        ".github/workflows/a.yml",
        WORKFLOW + '      - run: |\n          echo hi\n        script: "go(); // planted"\n',
    ),
    "8 image file with a longer name": ("docker/x/Dockerfile.dev", "FROM scratch\n# planted\n"),
    "7 script in a kotlin string": ("android/A.kt", 'val js = """\n  go(); // planted\n"""\n'),
}

CLEAN = {
    "address": ("src/a.py", 'URL = "https://example.com/a"\n'),
    "address beside code": ("src/a.py", "JS = \"var u = 'https://example.com/a';\"\n"),
    "address in an f-string": ("src/a.py", 'URL = f"{base}//cdn.example.com/a"\n'),
    "media types": ("src/a.py", 'ACCEPT = "image/*, text/*;q=0.8, */*"\n'),
    "file patterns": ("tests/a.py", 'GLOB = "src/**/*.py"\n'),
    "two file patterns": ("tests/a.py", 'GLOB = "src/*.py and docs/*/"\n'),
    "integer division in words": ("scripts/a.py", 'TEXT = "a // b is the whole part"\n'),
    "card with two faces": ("src/a.py", 'NAME = "Fire // Ice"\n'),
    "workflow script": (
        ".github/workflows/a.yml",
        SCRIPT_STEP + "            await go('https://example.com/a');\n",
    ),
    "build setting with a hash": ("android/gradle.properties", "a.color=#fff\n"),
    "quoted media types": ("src/a.py", 'PAGE = \'<input accept="image/*"> "*/*"\'\n'),
    "image ignore file": ("docker/x/Dockerfile.dockerignore", "# planted\n*\n"),
    "app link": ("android/A.kt", 'val u = "intent://example.com/a#Intent;scheme=x;end"\n'),
    "one-line kotlin address": ("android/A.kt", 'val u = "https://example.com/a"\n'),
    "kotlin address": ("android/A.kt", 'val u = """https://example.com/a"""\n'),
}


def _found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, text: str) -> list[tuple[int, str]]:
    file = tmp_path / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    monkeypatch.setattr(cs, "ROOT", tmp_path)
    return cs.comments_in(path)


@pytest.mark.parametrize("name", EARLIER)
def test_a_comment_the_check_already_caught_is_still_caught(name, tmp_path, monkeypatch):
    assert any("planted" in t for _, t in _found(tmp_path, monkeypatch, *EARLIER[name]))


@pytest.mark.parametrize("name", MISSED)
def test_a_comment_the_check_used_to_miss_is_caught(name, tmp_path, monkeypatch):
    assert any("planted" in t for _, t in _found(tmp_path, monkeypatch, *MISSED[name]))


@pytest.mark.parametrize("name", CLEAN)
def test_text_that_only_looks_like_a_comment_is_left_alone(name, tmp_path, monkeypatch):
    assert not _found(tmp_path, monkeypatch, *CLEAN[name])
