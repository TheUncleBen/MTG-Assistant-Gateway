from __future__ import annotations

import io

import numpy as np
from PIL import Image

SIDE = 12
LINEAR = np.array(
    [c / 255 / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in range(256)],
    np.float32,
)


def contrast(png: bytes) -> np.ndarray:
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    h, w = a.shape[0] // SIDE * SIDE, a.shape[1] // SIDE * SIDE
    a = a[:h, :w]
    lum = LINEAR[a[..., 0]] * 0.2126 + LINEAR[a[..., 1]] * 0.7152 + LINEAR[a[..., 2]] * 0.0722
    lum = lum.reshape(h // SIDE, SIDE, w // SIDE, SIDE)
    return (lum.max((1, 3)) + 0.05) / (lum.min((1, 3)) + 0.05)


def _boxes(hits: np.ndarray) -> list[tuple[int, int, int, int]]:
    left, out = {(int(y), int(x)) for y, x in zip(*np.nonzero(hits), strict=True)}, []
    while left:
        todo, cells = [left.pop()], []
        while todo:
            y, x = todo.pop()
            cells.append((y, x))
            near = {(y + i, x + j) for i in (-1, 0, 1) for j in (-2, -1, 0, 1, 2)} & left
            left -= near
            todo += near
        if len(cells) >= 2:
            ys, xs = [c[0] for c in cells], [c[1] for c in cells]
            out.append(
                (min(xs) * SIDE, min(ys) * SIDE, (max(xs) + 1) * SIDE, (max(ys) + 1) * SIDE),
            )
    return sorted(out, key=lambda b: (b[1], b[0]))


def faults(light: bytes, dark: bytes) -> list[tuple]:
    a, b = contrast(light), contrast(dark)
    if a.shape != b.shape:
        return [("size", a.shape, b.shape)]
    gone, weak = (a >= 3) & (b < 1.5), (a >= 4.5) & (b >= 1.5) & (b < 3)
    return [("gone", *q) for q in _boxes(gone)] + [("weak", *q) for q in _boxes(weak)]
