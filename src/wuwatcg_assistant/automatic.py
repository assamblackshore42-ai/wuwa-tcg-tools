"""Camera-independent calibration and motion gating for automatic recognition."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .card_back import CardBackPattern, fixed_card_polygon
from .recognition import (
    Image,
    Polygon,
    is_plausible_card_polygon,
    polygon_center_in_regions,
    polygon_dimensions,
    polygon_mask,
)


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
class MotionProposal:
    change_region: Polygon
    still_region: Polygon
    recognition_regions: tuple[Polygon, ...]


@dataclass(frozen=True, slots=True)
class MotionObservation:
    state: str
    regions: tuple[Polygon, ...] = ()
    changed_ratio: float = 0.0
    change_mask: Image | None = None
    proposals: tuple[MotionProposal, ...] = ()


class MotionDetector:
    """Keep each pre-motion area until its card-sized neighborhood settles."""

    def __init__(
        self,
        calibration: CardCalibration,
        settle_seconds: float = 0.25,
        back_pattern: CardBackPattern | None = None,
        known_backs: tuple[Polygon, ...] = (),
        allowed_regions: tuple[Polygon, ...] | None = None,
    ) -> None:
        self.calibration = calibration
        self.settle_seconds = settle_seconds
        self.back_pattern = back_pattern
        self.allowed_regions = allowed_regions
        self._allowed_mask = (
            polygon_mask(calibration.frame_size, allowed_regions)
            if allowed_regions is not None
            else None
        )
        self._back_regions = [
            region
            for region in known_backs
            if allowed_regions is None or polygon_center_in_regions(region, allowed_regions)
        ]
        self._previous: Image | None = None
        self._baseline: Image | None = None
        self._last_motion: Image | None = None
        self._versions: Image | None = None
        self._now = 0.0
        self._scale = 1.0
        self.revision = 0

    def _slices(self, region: Polygon) -> tuple[slice, slice]:
        points = np.asarray(region)
        left, top = np.floor(points.min(axis=0) * self._scale).astype(int)
        right, bottom = np.ceil(points.max(axis=0) * self._scale).astype(int)
        return slice(max(0, top), max(0, bottom)), slice(max(0, left), max(0, right))

    def region_revision(self, region: Polygon) -> int:
        if self._versions is None:
            return 0
        values = self._versions[self._slices(region)]
        return int(values.max()) if values.size else 0

    def is_region_still(self, region: Polygon) -> bool:
        if self._last_motion is None:
            return False
        values = self._last_motion[self._slices(region)]
        return bool(values.size and self._now - float(values.max()) >= self.settle_seconds)

    def update(self, frame: Image, now: float) -> MotionObservation:
        height, width = frame.shape[:2]
        if (width, height) != self.calibration.frame_size:
            return MotionObservation("recalibrate")
        scale = min(1.0, 640 / max(width, height))
        self._scale = scale
        self._now = now
        small = cv2.resize(frame, None, fx=scale, fy=scale)
        smoothed = cv2.GaussianBlur(small, (5, 5), 0)
        gray = cv2.cvtColor(smoothed, cv2.COLOR_BGR2GRAY)
        if self._previous is None:
            self._back_regions = [
                region
                for region in self._back_regions
                if self.back_pattern is not None and self.back_pattern.matches(frame, region)
            ]
            self._baseline = smoothed.copy()
            self._previous = smoothed
            self._last_motion = np.full(gray.shape, now, dtype=np.float64)
            self._versions = np.zeros(gray.shape, dtype=np.int64)
            return MotionObservation("settling")

        # A changed area proportional to a card also catches small/slow motions.
        card_area = self.calibration.card_size[0] * self.calibration.card_size[1] * scale**2
        illumination_sigma = max(2.0, self.calibration.card_size[0] * scale * 0.1)
        moving = _motion_pixels(self._previous, smoothed, illumination_sigma)
        allowed = (
            cv2.resize(
                self._allowed_mask, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_NEAREST
            )
            > 0
            if self._allowed_mask is not None
            else np.ones(gray.shape, dtype=bool)
        )
        moving &= allowed
        self._previous = smoothed
        assert self._last_motion is not None and self._versions is not None
        has_motion = np.count_nonzero(moving) > max(8, card_area * 0.015)
        if has_motion:
            self.revision += 1
            self._last_motion[moving] = now
            self._versions[moving] = self.revision

        assert self._baseline is not None
        baseline_gray = cv2.cvtColor(self._baseline, cv2.COLOR_BGR2GRAY)
        difference = (cv2.absdiff(gray, baseline_gray) > 24).astype(np.uint8) * 255
        ratio = float(np.count_nonzero(difference) / difference.size)
        settled = now - self._last_motion >= self.settle_seconds
        if (
            ratio > 0.65
            and bool(settled.all())
            and np.count_nonzero(_motion_pixels(self._baseline, smoothed, illumination_sigma))
            > difference.size * 0.1
        ):
            return MotionObservation("recalibrate", changed_ratio=ratio)
        difference[~allowed] = 0
        shadow = _shadow_pixels(self._baseline, smoothed, illumination_sigma)
        difference[shadow] = 0
        closed = cv2.morphologyEx(difference, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        closed[~allowed] = 0
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        proposals: list[MotionProposal] = []
        protected = np.zeros(gray.shape, dtype=bool)
        for region in self._back_regions.copy():
            if np.count_nonzero(difference[self._slices(region)]) < max(8, card_area * 0.03):
                continue
            if not self.is_region_still(region):
                protected[self._slices(region)] = True
                continue
            if self.back_pattern is not None and self.back_pattern.matches(frame, region):
                continue
            # A known back changed to something else. Its existing footprint
            # supplies the proposal even if only the interior artwork changed.
            proposals.append(MotionProposal(region, region, (region,)))
            self._back_regions.remove(region)
        short, long = self.calibration.card_size
        for contour in sorted(contours, key=cv2.contourArea, reverse=True):
            if cv2.contourArea(contour) < max(12, card_area * 0.06):
                continue
            x, y, w, h = cv2.boundingRect(contour)
            # Expand sparse differences to a card-sized ROI, allowing rotation.
            cx, cy = (x + w / 2) / scale, (y + h / 2) / scale
            half_w = max(w / scale / 2 + short * 0.2, long * 0.65)
            half_h = max(h / scale / 2 + short * 0.2, long * 0.65)
            left, right = max(0.0, cx - half_w), min(float(width), cx + half_w)
            top, bottom = max(0.0, cy - half_h), min(float(height), cy + half_h)
            box: Polygon = ((left, top), (right, top), (right, bottom), (left, bottom))
            if not self.is_region_still(box):
                # Do not gradually absorb one part of a moving card into the
                # background while another part still needs its settle time.
                protected[self._slices(box)] = True
                continue
            if not _card_shaped_change(contour, self.calibration.card_size, scale):
                continue
            change_region: Polygon = tuple(
                (float(point[0] / scale), float(point[1] / scale))
                for point in cv2.boxPoints(cv2.minAreaRect(contour))
            )  # type: ignore[assignment]
            if self.allowed_regions is not None and not polygon_center_in_regions(
                change_region, self.allowed_regions
            ):
                continue
            if any(_same_change(change_region, existing.change_region) for existing in proposals):
                continue
            search_regions = _card_search_regions(change_region, self.calibration.card_size)
            # Alternative positions for partial artwork must also be covered
            # by stillness checks and worker-result invalidation.
            box = _search_neighborhood(box, search_regions, self.calibration.frame_size)
            if not self.is_region_still(box):
                protected[self._slices(box)] = True
                continue
            if self.back_pattern is not None and self.back_pattern.matches(
                frame, search_regions[0]
            ):
                # Still refresh this area's background below: a later flip
                # must be compared to the back, not to the old empty table.
                if not any(_same_change(change_region, known) for known in self._back_regions):
                    self._back_regions.append(change_region)
                continue
            # Expanded neighborhoods may overlap even for different cards.
            # Preserve their source changes instead of merging the neighborhoods.
            proposals.append(MotionProposal(change_region, box, search_regions))
        refresh = settled & ~protected
        self._baseline[refresh] = smoothed[refresh]
        state = "moving" if has_motion else "settling" if not bool(settled.all()) else "watching"
        return MotionObservation(
            "changed" if proposals else state,
            tuple(proposal.recognition_regions[0] for proposal in proposals),
            ratio,
            difference,
            tuple(proposals),
        )


def _card_search_regions(
    change_region: Polygon, card_size: tuple[float, float]
) -> tuple[Polygon, ...]:
    points = np.asarray(change_region, dtype=np.float32)
    center, (width, height), angle = cv2.minAreaRect(points)
    if width > height:
        width, height = height, width
        angle += 90
    angle = (angle + 90) % 180 - 90
    short, long = card_size
    # Ten percent on EACH side, in the card's own orientation.
    size = (max(short, width) * 1.2, max(long, height) * 1.2)
    offset_x = max(0.0, (short - width) / 2) if width < short * 0.85 else 0.0
    offset_y = max(0.0, (long - height) / 2) if height < long * 0.85 else 0.0
    offsets_x = (0.0, -offset_x, offset_x) if offset_x else (0.0,)
    offsets_y = (0.0, -offset_y, offset_y) if offset_y else (0.0,)
    radians = np.deg2rad(angle)
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    return tuple(
        fixed_card_polygon(
            (center[0] + dx * cosine - dy * sine, center[1] + dx * sine + dy * cosine),
            size,
            angle,
        )
        for dy in offsets_y
        for dx in offsets_x
    )


def _search_neighborhood(
    original: Polygon, regions: tuple[Polygon, ...], frame_size: tuple[int, int]
) -> Polygon:
    points = np.asarray((original, *regions)).reshape(-1, 2)
    left, top = np.maximum(0, points.min(axis=0))
    right, bottom = np.minimum(frame_size, points.max(axis=0))
    return (
        (float(left), float(top)),
        (float(right), float(top)),
        (float(right), float(bottom)),
        (float(left), float(bottom)),
    )


def _same_change(first: Polygon, second: Polygon) -> bool:
    first_points = np.asarray(first, dtype=np.float32)
    second_points = np.asarray(second, dtype=np.float32)
    smaller = min(abs(cv2.contourArea(first_points)), abs(cv2.contourArea(second_points)))
    overlap, _ = cv2.intersectConvexConvex(first_points, second_points)
    return bool(smaller > 0 and overlap / smaller >= 0.8)


def _illumination_residual(before: Image, after: Image, sigma: float) -> tuple[Image, Image]:
    """Fit smooth lighting changes while retaining new edges and artwork.

    Both shadow arrival and departure must leave the local motion history
    unchanged. Bound the gain so a new object in darkness still counts as motion.
    """
    previous = before.astype(np.float32)
    current = after.astype(np.float32)
    old_light = cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY)
    new_light = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    local_old = cv2.GaussianBlur(old_light, (0, 0), sigma)
    local_new = cv2.GaussianBlur(new_light, (0, 0), sigma)
    gain = np.clip(local_new / np.maximum(local_old, 1.0), 0.35, 1 / 0.35)
    residual = np.max(np.abs(current - previous * gain[:, :, None]), axis=2)
    return gain, residual


def _motion_pixels(before: Image, after: Image, sigma: float) -> Image:
    old_gray = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    new_gray = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    _, residual = _illumination_residual(before, after, sigma)
    return (cv2.absdiff(old_gray, new_gray) > 18) & (residual > 18)


def _shadow_pixels(before: Image, after: Image, sigma: float) -> Image:
    """Suppress lighting-only changes, including a shadow becoming lighter."""
    gain, residual = _illumination_residual(before, after, sigma)
    old_light = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    return (old_light > 30) & (np.abs(gain - 1) > 0.02) & (residual < 10)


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
    # Shadows and similarly colored artwork can notch the difference outline.
    # Keep the original fill ratio above, but judge corners on its outer hull.
    hull = cv2.convexHull(contour)
    outline = cv2.approxPolyDP(hull, cv2.arcLength(hull, True) * 0.025, True)
    return 4 <= len(outline) <= 6
