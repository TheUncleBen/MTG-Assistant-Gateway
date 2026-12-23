from __future__ import annotations

import pytest

from tests import comment_scan as cs


def test_no_file_in_the_repository_holds_a_code_comment():
    found = []
    for path in cs.tracked():
        found.extend(f"{path}:{line}: {text[:100]}" for line, text in cs.comments_in(path))
    assert not found, "comments in code:\n" + "\n".join(found[:200])


@pytest.mark.parametrize(
    "src",
    [
        "x = 1  # a note\n",
        "# a note\nx = 1\n",
        "def f():\n    'a docstring'\n    return 1\n",
        "class A:\n    '''a docstring'''\n",
        "x = f()  # type: ignore[arg-type]\n",
        "x = 1  # noqa: E501 - a reason\n",
        "if x:  # pragma: no cover\n    pass\n",
    ],
)
def test_python_comments_and_docstrings_are_found(src):
    assert cs.py_comments("src/mtg_gateway/x.py", src)


@pytest.mark.parametrize(
    "src",
    [
        "x = 1  # noqa: E501\n",
        "# ruff: noqa: F811\nx = 1\n",
        "#!/usr/bin/env python3\nx = 1\n",
        "s = '# not a comment'\n",
        "def f():\n    return '''text'''\n",
    ],
)
def test_python_directives_and_strings_are_kept(src):
    assert not cs.py_comments("src/mtg_gateway/x.py", src)


@pytest.mark.parametrize(
    "src",
    [
        "var a = 1; // a note\n",
        "/* a note */\nvar a = 1;\n",
        "function f() {\n  /* a note\n     on two lines */\n  return 1;\n}\n",
        "/* eslint-disable no-var */\nvar a = 1;\n",
    ],
)
def test_script_comments_are_found(src):
    assert cs.c_comments(src, js=True)


@pytest.mark.parametrize(
    "src",
    [
        "var u = 'http://example.invalid/a';\n",
        "var r = /a\\/\\/b/g;\n",
        "var s = `/* inside a template */`;\n",
    ],
)
def test_script_strings_and_patterns_are_kept(src):
    assert not cs.c_comments(src, js=True)


def test_style_comments_are_found_and_markers_kept():
    assert cs.css_comments(".a{color:red} /* a note */\n")
    assert not cs.css_comments("/*@BASE@*/\n.a{color:red}\n")


@pytest.mark.parametrize(
    "src",
    [
        "#!/bin/sh\n# a note\necho hi\n",
        "echo hi # a note\n",
        'KEY="value" # a note\n',
        "# shellcheck disable=SC2086\necho $a\n",
    ],
)
def test_shell_comments_are_found(src):
    assert cs.hash_comments(src)


@pytest.mark.parametrize(
    "src",
    [
        "#!/bin/sh\necho hi\n",
        'echo "# not a comment"\n',
        "echo ${#list[@]} $#\n",
        "cat <<'EOF'\n# inside a here-document\nEOF\n",
    ],
)
def test_shell_strings_and_counts_are_kept(src):
    assert not cs.hash_comments(src)


def test_workflow_comments_are_found_in_steps_and_beside_values():
    assert cs.hash_comments(
        "jobs:\n  a:\n    steps:\n      - run: |\n          # a note\n          echo hi\n", yaml=True
    )
    assert cs.hash_comments("jobs:\n  a:\n    timeout-minutes: 5  # a note\n", yaml=True)


def test_a_pinned_add_on_keeps_its_version_note():
    pin = "      - uses: actions/checkout@" + "0" * 40 + " # v6.0.1\n"
    assert not cs.hash_comments("jobs:\n  a:\n    steps:\n" + pin, yaml=True)
    assert cs.hash_comments(
        "jobs:\n  a:\n    steps:\n" + pin.replace(" # v6.0.1", " # the newest"), yaml=True
    )


def test_user_facing_settings_files_keep_their_notes():
    assert cs.SETTINGS_FILES.search("deploy/compose/docker-compose.yml")
    assert cs.SETTINGS_FILES.search("deploy/.env.example")
