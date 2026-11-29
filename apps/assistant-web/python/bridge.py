"""Small JSON boundary shared by the browser worker and native benchmark."""

from __future__ import annotations

import hashlib
import json
import platform
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from wuwatcg_assistant import recognition
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionConfig, RecognitionEngine

_engine: RecognitionEngine | None = None


def initialize(directory: str, options: str = "{}") -> str:
    global _engine
    started = time.perf_counter()
    config = RecognitionConfig(**json.loads(options))
    engine = RecognitionEngine(CardCatalog.load(Path(directory)), config)
    engine.build_index()
    _engine = engine
    return json.dumps(
        {
            "index_ms": (time.perf_counter() - started) * 1000,
            "variants": engine.indexed_variant_count,
            "cards": len(engine.catalog.cards),
            "python": platform.python_version(),
            "opencv": cv2.__version__,
            "numpy": np.__version__,
            "opencv_threads": cv2.getNumThreads(),
            "engine_sha256": hashlib.sha256(Path(recognition.__file__).read_bytes()).hexdigest(),
            "config": asdict(config),
        }
    )


def recognize_bgr(frame: Any) -> str:
    if _engine is None:
        raise RuntimeError("Initialize the recognition engine first")
    result = _engine.recognize(frame, None)
    return json.dumps(
        {
            "recognition_ms": result.elapsed_ms,
            "confident": result.is_confident,
            "width": frame.shape[1],
            "height": frame.shape[0],
            "candidates": [
                {
                    "code": candidate.card.code,
                    "name": candidate.card.name,
                    "file_name": candidate.reference_path.name,
                    "inliers": candidate.inliers,
                    "inlier_ratio": candidate.inlier_ratio,
                    "score": candidate.score,
                    "polygon": candidate.polygon,
                }
                for candidate in result.candidates
            ],
        },
        ensure_ascii=False,
    )


def recognize_rgba(pixels: Any, width: int, height: int) -> str:
    rgba = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 4)
    return recognize_bgr(cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR))
