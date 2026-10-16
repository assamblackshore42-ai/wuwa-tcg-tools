"""Camera-independent calibration and motion gating for automatic recognition."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .recognition import Image, Polygon, is_plausible_card_polygon, polygon_dimensions


@dataclass(frozen=True, slots=True)
class CardCalibration:
    frame_size: tuple[int, int]
    card_size: tuple[float, float]

    @classmethod
    def from_polygon(cls, polygon: Polygon, frame_size: tuple[int, int]) -> CardCalibration:
        points = np.asarray(polygon, dtype=np.float32)
        width, height = frame_size
        if (
            not is_plausible_card_polygon(points, frame_size)
            or points[:, 0].min() < 0
            or points[:, 1].min() < 0
            or points[:, 0].max() > width
            or points[:, 1].max() > height
        ):
            raise ValueError("Calibration requires a complete visible card")
        return cls(frame_size, polygon_dimensions(polygon))


@dataclass(frozen=True, slots=True)
class MotionObservation:
    state: str
    regions: tuple[Polygon, ...] = ()
    changed_ratio: float = 0.0
    change_mask: Image | None = None


class MotionDetector:
    """Keep the pre-motion board until the entire view settles.

    This first version deliberately waits for global stillness. It exposes
    candidate boxes so camera/lighting failure cases can be tested manually.
    """

    def __init__(self, calibration: CardCalibration, settle_seconds: float = 0.25) -> None:
        self.calibration = calibration
        self.settle_seconds = settle_seconds
        self._previous: Image | None = None
        self._baseline: Image | None = None
        self._last_motion = 0.0
        self._armed = False
        self.revision = 0

    def update(self, frame: Image, now: float) -> MotionObservation:
        height, width = frame.shape[:2]
        if (width, height) != self.calibration.frame_size:
            return MotionObservation("recalibrate")
        scale = min(1.0, 640 / max(width, height))
        small = cv2.resize(frame, None, fx=scale, fy=scale)
        smoothed = cv2.GaussianBlur(small, (5, 5), 0)
        gray = cv2.cvtColor(smoothed, cv2.COLOR_BGR2GRAY)
        if self._previous is None:
            self._baseline = smoothed.copy()
            self._previous = gray
            self._last_motion = now
            return MotionObservation("settling")

        # A changed area proportional to a card also catches small/slow motions.
        card_area = self.calibration.card_size[0] * self.calibration.card_size[1] * scale**2
        moving = cv2.absdiff(gray, self._previous) > 18
        self._previous = gray
        if np.count_nonzero(moving) > max(8, card_area * 0.015):
            self._last_motion = now
            self.revision += 1
            return MotionObservation("moving")
        if now - self._last_motion < self.settle_seconds:
            return MotionObservation("settling")

        if not self._armed:
            self._baseline = smoothed.copy()
            self._armed = True
            return MotionObservation("watching")

        assert self._baseline is not None
        baseline_gray = cv2.cvtColor(self._baseline, cv2.COLOR_BGR2GRAY)
        difference = (cv2.absdiff(gray, baseline_gray) > 24).astype(np.uint8) * 255
        ratio = float(np.count_nonzero(difference) / difference.size)
        if ratio > 0.65:
            return MotionObservation("recalibrate", changed_ratio=ratio)
        shadow = _shadow_pixels(
            self._baseline, smoothed, max(2.0, self.calibration.card_size[0] * scale * 0.1)
        )
        difference[shadow] = 0
        closed = cv2.morphologyEx(difference, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[Polygon] = []
        short, long = self.calibration.card_size
        for contour in sorted(contours, key=cv2.contourArea, reverse=True):
            if cv2.contourArea(contour) < max(12, card_area * 0.06):
                continue
            if not _card_shaped_change(contour, self.calibration.card_size, scale):
                continue
            x, y, w, h = cv2.boundingRect(contour)
            # Expand sparse differences to a card-sized ROI, allowing rotation.
            cx, cy = (x + w / 2) / scale, (y + h / 2) / scale
            half_w = max(w / scale / 2 + short * 0.2, long * 0.65)
            half_h = max(h / scale / 2 + short * 0.2, long * 0.65)
            left, right = max(0.0, cx - half_w), min(float(width), cx + half_w)
            top, bottom = max(0.0, cy - half_h), min(float(height), cy + half_h)
            box: Polygon = ((left, top), (right, top), (right, bottom), (left, bottom))
            # Merge overlapping proposals to avoid repeating one fragmented card.
            remaining = boxes.copy()
            for existing in remaining:
                if _overlaps(box, existing):
                    left = min(box[0][0], existing[0][0])
                    top = min(box[0][1], existing[0][1])
                    right = max(box[2][0], existing[2][0])
                    bottom = max(box[2][1], existing[2][1])
                    box = ((left, top), (right, top), (right, bottom), (left, bottom))
                    boxes.remove(existing)
            boxes.append(box)
        self._baseline = smoothed.copy()
        return MotionObservation(
            "changed" if boxes else "watching", tuple(boxes), ratio, difference
        )


def _overlaps(first: Polygon, second: Polygon) -> bool:
    return (
        first[0][0] < second[2][0]
        and second[0][0] < first[2][0]
        and first[0][1] < second[2][1]
        and second[0][1] < first[2][1]
    )


def _shadow_pixels(before: Image, after: Image, sigma: float) -> Image:
    """Ignore smooth dimming that preserves the background's color/texture.

    A locally estimated gain cannot explain abrupt new edges or artwork as
    well as a broad shadow. This is a heuristic, not semantic shadow detection.
    """
    previous = before.astype(np.float32)
    current = after.astype(np.float32)
    old_light = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    new_light = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    local_old = cv2.GaussianBlur(old_light, (0, 0), sigma)
    local_new = cv2.GaussianBlur(new_light, (0, 0), sigma)
    gain = local_new / np.maximum(local_old, 1.0)
    residual = np.max(np.abs(current - previous * gain[:, :, None]), axis=2)
    return (old_light > 30) & (gain >= 0.35) & (gain < 0.98) & (residual < 10)


def _card_shaped_change(contour: Image, card_size: tuple[float, float], scale: float) -> bool:
    """Check the unpadded change, before an arm becomes a card-sized ROI."""
    _, dimensions, _ = cv2.minAreaRect(contour)
    short, long = sorted(float(side) / scale for side in dimensions)
    expected_short, expected_long = card_size
    if not (
        expected_short * 0.45 <= short <= expected_short * 1.5
        and expected_long * 0.45 <= long <= expected_long * 1.5
    ):
        return False
    rectangle_area = short * long * scale**2
    area = cv2.contourArea(contour)
    if rectangle_area <= 0 or area / rectangle_area < 0.7:
        return False
    outline = cv2.approxPolyDP(contour, cv2.arcLength(contour, True) * 0.025, True)
    return 4 <= len(outline) <= 6
