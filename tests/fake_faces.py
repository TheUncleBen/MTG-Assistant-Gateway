from __future__ import annotations

import io
import re
from functools import cache

FACES = {"front": ((250, 350), (37, 99, 235), "FRONT"), "back": ((260, 364), (190, 24, 93), "BACK")}
_FACE = re.compile(r"/(front|back)/")


@cache
def face_png(face: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    size, colour, word = FACES[face]
    img = Image.new("RGB", size, colour)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=48)
    left, top, right, bottom = draw.textbbox((0, 0), word, font=font)
    draw.text(
        ((size[0] - right + left) / 2 - left, (size[1] - bottom + top) / 2 - top),
        word,
        fill="white",
        font=font,
    )
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def face_of(url: str) -> str:
    m = _FACE.search(url)
    return m.group(1) if m else "front"


def serve_faces(route) -> None:
    route.fulfill(status=200, content_type="image/png", body=face_png(face_of(route.request.url)))
