from __future__ import annotations

from packaging.requirements import Requirement


def pins(text: str, environment: dict[str, str] | None = None) -> dict[str, str]:
    held: dict[str, str] = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" not in line.split(";", 1)[0]:
            continue
        wanted = Requirement(line)
        if wanted.marker is not None and not wanted.marker.evaluate(environment):
            continue
        if wanted.name in held:
            raise ValueError(f"{wanted.name} has two pins for one Python")
        held[wanted.name] = next(iter(wanted.specifier)).version
    return held
