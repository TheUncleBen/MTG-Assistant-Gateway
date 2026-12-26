import re
from pathlib import Path

import pytest
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]

FLOORS = {
    "pillow": ("13.0.0", "image uploads"),
    "joserfc": ("1.7.6", "sign-in token checks"),
    "certifi": ("2026.10.19", "outbound TLS trust store"),
    "opentelemetry-api": ("1.45.2", "trace headers on MCP requests"),
}

IMAGE_FLOORS = {"binwiederhier/ntfy": ("2.39.0", "push notification server")}
STACK_FILES = ("deploy/portainer-stack.yml", "deploy/compose/docker-compose.yml")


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


@pytest.mark.parametrize("path", STACK_FILES)
def test_the_stack_files_name_images_at_or_above_their_security_floor(path: str):
    text = (ROOT / path).read_text(encoding="utf-8")
    named = dict(re.findall(r"^    image: ([^:\s]+):v([0-9.]+)@sha256:[0-9a-f]{64}$", text, re.M))
    low = [
        f"{name} {named.get(name)} < {floor} ({why})"
        for name, (floor, why) in IMAGE_FLOORS.items()
        if name not in named or Version(named[name]) < Version(floor)
    ]
    assert not low, f"images in {path} below their security floor: " + "; ".join(low)


def test_both_stack_files_name_the_same_ntfy_image():
    named = {
        re.search(r"image: (binwiederhier/ntfy:\S+)", (ROOT / p).read_text(encoding="utf-8")).group(1)
        for p in STACK_FILES
    }
    assert len(named) == 1, named
