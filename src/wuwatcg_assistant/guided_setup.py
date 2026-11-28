"""Automatic front registration followed by an explicitly captured card back."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import cv2
import numpy as np

from .automatic import CardCalibration
from .card_back import CardBackMode, CardBackPattern, extract_fixed_card, fixed_card_polygon
from .recognition import Image, Polygon, RecognitionCandidate, RecognitionResult, polygon_dimensions


class SetupStage(StrEnum):
    FRONT = "front"
    BACK = "back"
    READY = "ready"


@dataclass(frozen=True, slots=True)
class SetupRequest:
    frame: Image
    region: Polygon
    stage: SetupStage
    revision: int


class GuidedSetup:
    def __init__(self, frame_size: tuple[int, int]) -> None:
        self.frame_size = frame_size
        width, height = frame_size
        self.guide: Polygon = (
            (width * 0.2, height * 0.1),
            (width * 0.8, height * 0.1),
            (width * 0.8, height * 0.9),
            (width * 0.2, height * 0.9),
        )
        self.stage = SetupStage.FRONT
        self.calibration: CardCalibration | None = None
        self.pattern: CardBackPattern | None = None
        self.back_region: Polygon | None = None
        self.front: RecognitionCandidate | None = None
        self._front_confirmation: RecognitionCandidate | None = None
        self._previous: Image | None = None
        self._anchor: Image | None = None
        self._last_motion = 0.0
        self._next_attempt = 0.0
        self._completed_request: SetupRequest | None = None
        self.revision = 0

    def observe(self, frame: Image, now: float) -> None:
        if (frame.shape[1], frame.shape[0]) != self.frame_size:
            raise ValueError("Camera resolution changed during setup")
        width, height = self.frame_size
        crop = frame[int(height * 0.1) : int(height * 0.9), int(width * 0.2) : int(width * 0.8)]
        small = cv2.resize(crop, (240, 180))
        small = cv2.GaussianBlur(small, (5, 5), 0)
        moving = self._previous is None or self._anchor is None
        if self._previous is not None and self._anchor is not None:
            moving = any(
                np.count_nonzero(np.max(cv2.absdiff(small, reference), axis=2) > 18)
                > small.shape[0] * small.shape[1] * 0.01
                for reference in (self._previous, self._anchor)
            )
        if moving:
            self.revision += 1
            self._last_motion = now
            self._anchor = small.copy()
            self.failed()
        self._previous = small

    def request(self, frame: Image, now: float) -> SetupRequest | None:
        if self.stage != SetupStage.FRONT or self._previous is None:
            return None
        if now - self._last_motion < 0.8 or now < self._next_attempt:
            return None
        self._next_attempt = now + 0.6
        return SetupRequest(frame.copy(), self.guide, self.stage, self.revision)

    def failed(self) -> None:
        self._front_confirmation = None

    def complete(self, request: SetupRequest, result: RecognitionResult) -> None:
        if request is self._completed_request:
            return
        self._completed_request = request
        if request.stage != self.stage or request.revision != self.revision:
            return
        if self.stage == SetupStage.FRONT:
            self._confirm_front(request.frame, result)

    def _confirm_front(self, frame: Image, result: RecognitionResult) -> None:
        candidate = result.primary
        if not result.is_confident or candidate is None:
            self.failed()
            return
        if not all(
            cv2.pointPolygonTest(np.asarray(self.guide, np.float32), point, False) >= 0
            for point in candidate.polygon
        ):
            self.failed()
            return
        try:
            calibration = CardCalibration.from_polygon(candidate.polygon, self.frame_size)
            if min(calibration.card_size) < 16:
                raise ValueError("Card is too small")
        except ValueError:
            self.failed()
            return
        previous = self._front_confirmation
        self._front_confirmation = candidate
        if (
            previous is None
            or previous.card.code != candidate.card.code
            or not _same_position(previous.polygon, candidate.polygon, calibration.card_size)
        ):
            return
        self.front = candidate
        self.calibration = calibration
        self.stage = SetupStage.BACK
        self.revision += 1
        self.failed()

    @property
    def back_capture_region(self) -> Polygon | None:
        if self.calibration is None:
            return None
        width, height = self.frame_size
        return fixed_card_polygon((width / 2, height / 2), self.calibration.card_size, 0)

    def capture_back(self, frame: Image) -> None:
        """Trust the user's placement; do not gate capture on automatic matching."""
        if self.stage != SetupStage.BACK or self.calibration is None:
            raise ValueError("Register the face-up card before capturing its back")
        if (frame.shape[1], frame.shape[0]) != self.frame_size:
            raise ValueError("Camera resolution changed during setup")
        region = self.back_capture_region
        assert region is not None
        sample = extract_fixed_card(frame, region, self.calibration.card_size)
        try:
            pattern = CardBackPattern(sample, self.calibration.card_size, CardBackMode.SOLID)
        except ValueError:
            pattern = CardBackPattern(sample, self.calibration.card_size)
        self.pattern, self.back_region = pattern, region
        self.stage = SetupStage.READY
        self.revision += 1


def _same_position(first: Polygon, second: Polygon, size: tuple[float, float]) -> bool:
    distance = np.linalg.norm(np.mean(first, axis=0) - np.mean(second, axis=0))
    dimensions = polygon_dimensions(second)
    return bool(
        distance < size[0] * 0.2
        and all(
            0.85 <= actual / expected <= 1.15
            for actual, expected in zip(dimensions, size, strict=True)
        )
    )
