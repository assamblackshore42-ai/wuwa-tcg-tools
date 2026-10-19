"""Measure the unchanged native SIFT engine using the browser's fixture suite."""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import time
from pathlib import Path

from wuwatcg_assistant.recognition import decode_image

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, choices=range(1, 21), default=3)
    parser.add_argument("--output", type=Path, default=ROOT / ".cache/assistant-native.json")
    arguments = parser.parse_args()
    spec = importlib.util.spec_from_file_location(
        "bridge", ROOT / "apps/assistant-web/python/bridge.py"
    )
    assert spec is not None and spec.loader is not None
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    initialization = json.loads(bridge.initialize(str(ROOT / "assets/cards")))
    directory = ROOT / "apps/assistant-web/public/fixtures"
    cases = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    samples = []
    for case in cases:
        frame = decode_image(directory / case["name"])
        bridge.recognize_bgr(frame)  # Excluded warm-up, same as the browser suite.
        for repeat in range(arguments.repetitions):
            started = time.perf_counter()
            result = json.loads(bridge.recognize_bgr(frame))
            result["total_ms"] = (time.perf_counter() - started) * 1000
            result.update(case=case["name"], expected=case["expected"], repeat=repeat)
            found = result["candidates"][0]["code"] if result["candidates"] else None
            result["correct"] = found == case["expected"]
            samples.append(result)
            print(
                f"{case['name']} #{repeat + 1}: {result['recognition_ms']:.1f} ms, "
                f"correct={result['correct']}"
            )
    report = {
        "runtime": "native",
        "platform": platform.platform(),
        "initialization": initialization,
        "samples": samples,
    }
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Report: {arguments.output}")


if __name__ == "__main__":
    main()
