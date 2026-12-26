import re
from pathlib import Path

import pytest
from packaging.version import Version

from .pins import pins

ROOT = Path(__file__).resolve().parents[1]

FLOORS = {
    "pillow": ("13.0.0", "image uploads"),
    "joserfc": ("1.7.6", "sign-in token checks"),
    "certifi": ("2026.10.19", "outbound TLS trust store"),
    "opentelemetry-api": ("1.45.2", "trace headers on MCP requests"),
}

IMAGE_FLOORS = {"binwiederhier/ntfy": ("2.39.0", "push notification server")}
STACK_FILES = ("deploy/portainer-stack.yml", "deploy/compose/docker-compose.yml")


def _pins(path: str = "constraints.txt", python: str | None = None) -> dict[str, Version]:
    text = (ROOT / path).read_text(encoding="utf-8")
    held = pins(text, {"python_version": python} if python else None)
    return {name.lower(): Version(version) for name, version in held.items()}


@pytest.mark.parametrize("python", ["3.11", "3.12"])
def test_every_pin_is_at_or_above_its_security_floor(python: str):
    held = _pins(python=python)
    low = [
        f"{name} {held.get(name)} < {floor} ({why})"
        for name, (floor, why) in FLOORS.items()
        if name not in held or held[name] < Version(floor)
    ]
    assert not low, "pins below their security floor: " + "; ".join(low)


def test_the_research_image_pins_meet_the_same_floors():
    held = _pins("docker/mystic-forge/constraints.txt", "3.14")
    low = [
        f"{name} {held[name]} < {floor} ({why})"
        for name, (floor, why) in FLOORS.items()
        if name in held and held[name] < Version(floor)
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
