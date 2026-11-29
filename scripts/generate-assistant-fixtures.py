"""Generate reproducible local-only inputs from the desktop reference images."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import decode_image

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "apps/assistant-web/public/fixtures"


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    catalog = CardCatalog.load(ROOT / "assets/cards")
    cases = []
    corners = np.float32([[280, 100], [590, 130], [620, 640], [250, 610]])
    for index, code in enumerate(["BP01-050", "BP01-049", "BP01-051"]):
        card = catalog.by_code(code)
        image = decode_image(card.variants[0].image_path)
        height, width = image.shape[:2]
        source = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
        transform = cv2.getPerspectiveTransform(source, corners)
        frame = cv2.warpPerspective(image, transform, (960, 720), borderValue=(45, 55, 40))
        if index == 1:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        if index == 2:
            cv2.rectangle(frame, (240, 500), (630, 650), (70, 80, 90), -1)
        name = f"card-{index + 1}.png"
        cv2.imencode(".png", frame)[1].tofile(OUTPUT / name)
        cases.append(
            {"name": name, "expected": code, "kind": ["perspective", "rotated", "occluded"][index]}
        )
    blank = np.full((720, 960, 3), (45, 55, 40), np.uint8)
    cv2.imencode(".png", blank)[1].tofile(OUTPUT / "blank.png")
    cases.append({"name": "blank.png", "expected": None, "kind": "negative"})
    # A non-uniform negative input exercises matching rather than only the no-features path.
    noise = np.random.default_rng(42).integers(0, 256, (720, 960, 3), dtype=np.uint8)
    cv2.imencode(".png", noise)[1].tofile(OUTPUT / "noise.png")
    cases.append({"name": "noise.png", "expected": None, "kind": "negative"})
    (OUTPUT / "manifest.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(f"Generated {len(cases)} fixtures in {OUTPUT}")


if __name__ == "__main__":
    main()
