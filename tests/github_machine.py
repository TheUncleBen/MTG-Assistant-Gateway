from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWN = Path(__file__).with_name("github_machine.json")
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

    pins = {}
    for line in (ROOT / "constraints.txt").read_text().split():
        name = line.partition("==")[0]
        try:
            pins[name] = version(name)
        except Exception:
            pins[name] = "not installed"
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
        "packages": pins,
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


def main(argv: list[str] | None = None) -> int:
    cmd = (argv or sys.argv[1:] or ["check"])[0]
    got = read()
    if cmd == "show":
        print(json.dumps(got, ensure_ascii=False))
        return 0
    if cmd == "save":
        KNOWN.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0
    found = differences(json.loads(KNOWN.read_text(encoding="utf-8")), got)
    for line in found[:40]:
        print(line)
    print(f"{len(found)} differences from the GitHub machine" if found else "same tools and fonts as GitHub")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
