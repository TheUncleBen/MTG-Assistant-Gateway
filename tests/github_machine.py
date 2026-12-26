from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from tests.pins import pins

ROOT = Path(__file__).resolve().parent.parent
KNOWN = Path(__file__).with_name("github_machine.json")
HOME = Path(os.environ.get("MTG_GITHUB_MACHINE", "~/.cache/mtg-github-machine")).expanduser()
UBUNTU = "http://archive.ubuntu.com/ubuntu/pool/"
FONT_CONFIG = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
<dir>{root}/usr/share/fonts</dir>
<cachedir>{root}/cache</cachedir>
{rules}
</fontconfig>
"""
STACKS = {
    "page": "var(--font-sans,system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif)",
    "system-ui": "system-ui",
    "sans-serif": "sans-serif",
    "Arial": "Arial",
    "Helvetica": "Helvetica",
    "Segoe UI": "'Segoe UI',monospace",
    "Roboto": "Roboto,monospace",
    "Inter": "Inter,monospace",
    "Lato": "Lato,monospace",
    "serif": "serif",
    "monospace": "monospace",
    "ui-monospace": "ui-monospace,serif",
    "SFMono-Regular": "SFMono-Regular,serif",
    "Menlo": "Menlo,serif",
    "Consolas": "Consolas,serif",
}
WORDS = [
    "Archiveddecksnolongerplayedbutkeptforreference",
    "Aesi, Tyrant of Gyre Strait · 1,234.56 €",
    "Lim-Dûl’s Vault ⋮ × − ✓ → ★ … ▾",
    "渦まく知識 뇌폭풍 หมอก",
    "🃏🔒⚙️",
]
MEASURE = """([stacks, words]) => {
  const out = {};
  for (const [name, family] of Object.entries(stacks))
    for (const [size, weight] of [[14, 400], [16, 400], [16, 600], [28, 700]]) {
      out[`${name} ${size}px ${weight}`] = words.map((w) => {
        const s = document.createElement("span");
        s.style.cssText = `position:absolute;white-space:pre;font:${weight} ${size}px/normal ${family}`;
        s.textContent = w;
        document.body.append(s);
        const r = s.getBoundingClientRect();
        s.remove();
        return [Math.round(r.width * 100) / 100, Math.round(r.height * 100) / 100];
      });
    }
  return out;
}"""


def read() -> dict:
    from importlib.metadata import version

    from playwright.sync_api import sync_playwright

    from tests.test_scan_browser import _chromium_path

    installed = {}
    for name in pins((ROOT / "constraints.txt").read_text(encoding="utf-8")):
        try:
            installed[name] = version(name)
        except Exception:
            installed[name] = "not installed"
    path = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=path)
        page = browser.new_page()
        widths = page.evaluate(MEASURE, [STACKS, WORDS])
        chromium = browser.version
        browser.close()
    node = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
    return {
        "python": ".".join(platform.python_version_tuple()[:2]),
        "node": node.partition(".")[0],
        "chromium": chromium,
        "packages": installed,
        "text": widths,
    }


def differences(want: dict, got: dict) -> list[str]:
    tools = ("python", "node", "chromium")
    out = [f"{k}: GitHub {want[k]}, here {got[k]}" for k in tools if want[k] != got[k]]
    for k in ("packages", "text"):
        for name in sorted(want[k].keys() | got[k].keys()):
            a, b = want[k].get(name), got[k].get(name)
            if a != b:
                out.append(f"{name}: GitHub {a}, here {b}")
    return out


def save(log: str) -> int:
    line = next((x for x in log.splitlines() if '"chromium"' in x and '"text"' in x), None)
    if line is None:
        raise SystemExit("this log has no line from tests.github_machine show")
    held = json.loads(KNOWN.read_text(encoding="utf-8")) if KNOWN.exists() else {}
    held |= json.loads(line[line.index("{") :])
    KNOWN.write_text(json.dumps(held, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def rule_file(root: Path, entry: Path) -> Path:
    if entry.is_symlink():
        target = os.readlink(entry)
    else:
        text = entry.read_text(encoding="utf-8")
        if "<" in text:
            return entry
        target = text.strip()
    found = root / target.lstrip("/") if target.startswith("/") else entry.parent / target
    return Path(os.path.normpath(found))


def fonts(root: Path, wanted: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for path, sha in wanted.items():
        deb = root / Path(path).name
        if not deb.exists():
            with urllib.request.urlopen(UBUNTU + path, timeout=120) as r:
                raw = r.read()
            if hashlib.sha256(raw).hexdigest() != sha:
                raise SystemExit(f"{path} is not the package GitHub has")
            deb.write_bytes(raw)
        subprocess.run(["dpkg-deb", "-x", str(deb), str(root)], check=True)
    rules = root / "rules"
    for old in (rules, root / "cache"):
        shutil.rmtree(old, ignore_errors=True)
    rules.mkdir()
    for entry in sorted((root / "etc/fonts/conf.d").glob("*.conf")):
        shutil.copy(rule_file(root, entry), rules / entry.name)
    conf = root / "fonts.conf"
    names = sorted(f.name for f in rules.iterdir())
    listed = "\n".join(f"<include>{rules / name}</include>" for name in names)
    conf.write_text(FONT_CONFIG.format(root=root, rules=listed), encoding="utf-8")
    return conf


def prepare(home: Path = HOME) -> dict[str, str]:
    want = json.loads(KNOWN.read_text(encoding="utf-8"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLAYWRIGHT_")}
    python = shutil.which(f"python{want['python']}")
    if not python:
        raise SystemExit(f"Python {want['python']} is not on this machine")
    venv = home / "venv"
    if not (venv / "bin/python").exists():
        subprocess.run([python, "-m", "venv", str(venv)], check=True)
    pip = [str(venv / "bin/python"), "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    subprocess.run([*pip, "-c", "constraints.txt", "-e", ".[dev]"], cwd=ROOT, check=True)
    node = home / "node"
    subprocess.run(
        [
            "npm",
            "install",
            "--silent",
            "--no-save",
            "--ignore-scripts",
            "--prefix",
            str(node),
            want["node_package"],
        ],
        check=True,
    )
    program = next(node.glob("node_modules/node-linux-*/bin"))
    env["PATH"] = os.pathsep.join([str(venv / "bin"), str(program), env["PATH"]])
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(home / "browsers")
    env["PYTHONPATH"] = f"{ROOT / 'src'}{os.pathsep}{ROOT}"
    env["FONTCONFIG_FILE"] = str(fonts(home / "fonts", want["fonts"]))
    subprocess.run(["python", "scripts/fetch_ocr_assets.py"], cwd=ROOT, env=env, check=True)
    subprocess.run(["playwright", "install", "chromium"], cwd=ROOT, env=env, check=True)
    return env


def run(tests: list[str]) -> int:
    env = prepare()

    def step(*cmd: str) -> int:
        return subprocess.run(["python", "-m", *cmd], cwd=ROOT, env=env).returncode

    if step("tests.github_machine", "check"):
        return 1
    pytest = ("pytest", "-q", "-rfEs", "-n", "auto", "--maxschedchunk=1")
    matrix = "tests/test_ui_matrix_browser.py"
    first = [t for t in tests if t.startswith(matrix)] or [matrix]
    rest = [t for t in tests if not t.startswith(matrix)]
    code = step(*pytest, *first)
    return code or (step(*pytest, *rest) if rest else 0)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    cmd = args[0] if args else "run"
    if cmd == "run":
        return run(args[1:])
    if cmd not in ("show", "save", "check"):
        raise SystemExit("python3 -m tests.github_machine [run [TEST...] | check | show | save LOG]")
    if cmd == "save":
        return save(Path(args[1]).read_text(encoding="utf-8", errors="replace"))
    got = read()
    if cmd == "show":
        print(json.dumps(got, ensure_ascii=False))
        return 0
    found = differences(json.loads(KNOWN.read_text(encoding="utf-8")), got)
    for line in found[:40]:
        print(line)
    print(f"{len(found)} differences from the GitHub machine" if found else "same tools and fonts as GitHub")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
