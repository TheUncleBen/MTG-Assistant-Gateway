from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]

FLOORS = {
    "pillow": ("13.0.0", "image uploads"),
    "joserfc": ("1.7.6", "sign-in token checks"),
    "certifi": ("2026.10.19", "outbound TLS trust store"),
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
    pins = _pins("docker/mystic-forge/constraints.txt")
    low = [
        f"{name} {pins[name]} < {floor} ({why})"
        for name, (floor, why) in FLOORS.items()
        if name in pins and pins[name] < Version(floor)
    ]
    assert not low, "Mystic Forge pins below their security floor: " + "; ".join(low)
