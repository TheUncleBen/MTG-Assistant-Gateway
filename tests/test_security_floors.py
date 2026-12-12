"""Pinned dependencies stay at or above the first release that fixes a published advisory.

constraints.txt decides what the image and CI install. Each floor below is the first fixed
release named by the advisory; lowering a pin under it reopens that advisory. Raise a floor when
an audit (pip-audit) names a newer fix for a package the gateway ships.
"""

from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]

# package -> (first fixed release, why it matters to the gateway)
FLOORS = {
    # Memory-safety and denial-of-service fixes in image decoders; members upload pictures
    # (profile picture, list art, scanner photos) that the gateway opens with Pillow.
    "pillow": ("13.0.0", "image uploads"),
    # GHSA-9pg5-8c7x-5hfx: compact JWS split before size checks (pre-auth memory use).
    "joserfc": ("1.7.6", "sign-in token checks"),
    # GHSA-6q48-6c7w-9gw2: removes emSign roots whose intermediates were compromised.
    "certifi": ("2026.10.18", "outbound TLS trust store"),
    # GHSA-xcq7-p3pf-p88h, GHSA-mf5v-w3w3-f6cg: tracestate/traceparent regex DoS (MCP SDK).
    "opentelemetry-api": ("1.45.2", "trace headers on MCP requests"),
}


def _pins(path: str = "constraints.txt") -> dict[str, Version]:
    pins = {}
    for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip().lower()] = Version(version.strip())
    return pins


def test_every_pin_is_at_or_above_its_security_floor():
    pins = _pins()
    low = [
        f"{name} {pins.get(name)} < {floor} ({why})"
        for name, (floor, why) in FLOORS.items()
        if name not in pins or pins[name] < Version(floor)
    ]
    assert not low, "pins below their security floor: " + "; ".join(low)


def test_the_research_image_pins_meet_the_same_floors():
    # The Mystic Forge image has its own constraints; a package it shares with the gateway
    # meets the same floor there.
    pins = _pins("docker/mystic-forge/constraints.txt")
    low = [
        f"{name} {pins[name]} < {floor} ({why})"
        for name, (floor, why) in FLOORS.items()
        if name in pins and pins[name] < Version(floor)
    ]
    assert not low, "Mystic Forge pins below their security floor: " + "; ".join(low)
