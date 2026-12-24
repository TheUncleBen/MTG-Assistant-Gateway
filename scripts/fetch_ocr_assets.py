#!/usr/bin/env python3

from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "src" / "mtg_gateway" / "scan" / "static" / "vendor"
MODEL_DIR = ROOT / "src" / "mtg_gateway" / "scan" / "model"
MODELS = [
    {
        "url": "https://storage.googleapis.com/mediapipe-models/image_embedder/mobilenet_v3_small/float32/1/"
        "mobilenet_v3_small.tflite",
        "sha256": "bbbb4c51a55a53905af1daec995ca1aae355046f8839bb8c9f5ce9271394bc40",
        "save_as": "mobilenet_v3_small.tflite",
    },
]

TESSERACT_JS = "7.0.0"
TESSERACT_CORE = "7.0.0"
TESSDATA_FAST_COMMIT = "87416418657359cb625c412a48b6e1d6d41c29bd"
ASSETS = [
    {
        "url": f"https://registry.npmjs.org/tesseract.js/-/tesseract.js-{TESSERACT_JS}.tgz",
        "sha256": "9a93bf51c3387f945d10a24bf8b3a4bf2e45c7c7161b8242aafbaf9d3c4b606a",
        "extract": {
            "package/dist/tesseract.min.js": "tesseract.min.js",
            "package/dist/worker.min.js": "worker.min.js",
            "package/dist/tesseract.min.js.LICENSE.txt": "tesseract.min.js.LICENSE.txt",
            "package/dist/worker.min.js.LICENSE.txt": "worker.min.js.LICENSE.txt",
            "package/LICENSE.md": "LICENSE.tesseract.js.md",
        },
    },
    {
        "url": f"https://registry.npmjs.org/tesseract.js-core/-/tesseract.js-core-{TESSERACT_CORE}.tgz",
        "sha256": "ba584355515eaff877552022853c0e71f2cb70466e759d1d6940484929718ee0",
        "extract": {
            "package/tesseract-core-lstm.wasm.js": "core/tesseract-core-lstm.wasm.js",
            "package/tesseract-core-simd-lstm.wasm.js": "core/tesseract-core-simd-lstm.wasm.js",
            "package/tesseract-core-relaxedsimd-lstm.wasm.js": "core/tesseract-core-relaxedsimd-lstm.wasm.js",
            "package/LICENSE": "LICENSE.tesseract.js-core",
        },
    },
    {
        "url": f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{TESSDATA_FAST_COMMIT}/eng.traineddata",
        "sha256": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
        "save_as": "lang/eng.traineddata",
    },
]
GZIP_MIN_BYTES = 64 * 1024


BUSY = frozenset({429, 500, 502, 503, 504})
WAITS = (5, 15, 45)


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "mtg-assistant-gateway-asset-fetch/1"})
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except (OSError, http.client.IncompleteRead) as exc:
            busy = not isinstance(exc, urllib.error.HTTPError) or exc.code in BUSY
            if wait is None or not busy:
                raise
            print(f"  {exc}; trying again in {wait} s")
            time.sleep(wait)
    raise AssertionError


def verify(data: bytes, expected: str, url: str) -> None:
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        sys.exit(f"checksum mismatch for {url}\n  expected {expected}\n  got      {got}")


def write(rel: str, data: bytes) -> None:
    dest = VENDOR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    if len(data) >= GZIP_MIN_BYTES:
        with gzip.open(str(dest) + ".gz", "wb", compresslevel=9) as gz:
            gz.write(data)
    print(f"  {rel}  {len(data) / 1e6:.1f} MB")


def main() -> int:
    if VENDOR.exists():
        shutil.rmtree(VENDOR)
    VENDOR.mkdir(parents=True)
    for asset in ASSETS:
        print(asset["url"])
        data = fetch(asset["url"])
        verify(data, asset["sha256"], asset["url"])
        if "save_as" in asset:
            write(asset["save_as"], data)
            continue
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = {m.name: m for m in tar.getmembers()}
            for src, rel in asset["extract"].items():
                member = members.get(src)
                if member is None:
                    sys.exit(f"{src} missing from {asset['url']}")
                fh = tar.extractfile(member)
                if fh is None:
                    sys.exit(f"{src} is not a file")
                write(rel, fh.read())
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for model in MODELS:
        print(model["url"])
        data = fetch(model["url"])
        verify(data, model["sha256"], model["url"])
        (MODEL_DIR / model["save_as"]).write_bytes(data)
        print(f"  model/{model['save_as']}  {len(data) / 1e6:.1f} MB")
    (VENDOR / "VERSIONS.txt").write_text(
        f"tesseract.js {TESSERACT_JS}\ntesseract.js-core {TESSERACT_CORE}\n"
        f"tessdata_fast {TESSDATA_FAST_COMMIT} eng.traineddata sha256 " + ASSETS[2]["sha256"] + "\n",
        encoding="utf-8",
    )
    print("done:", VENDOR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
