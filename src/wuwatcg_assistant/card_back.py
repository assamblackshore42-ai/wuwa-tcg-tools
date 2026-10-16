"""A session-local reference for excluding visible card backs."""

from __future__ import annotations

import math

import cv2
import numpy as np

from .recognition import Image, Point, Polygon, polygon_dimensions


def fixed_card_polygon(center: Point, card_size: tuple[float, float], angle: float) -> Polygon:
    """Place the calibrated portrait rectangle without allowing resizing."""
    width, height = card_size
    radians = math.radians(angle)
    cosine, sine = math.cos(radians), math.sin(radians)
    corners = (
        (-width / 2, -height / 2),
        (width / 2, -height / 2),
        (width / 2, height / 2),
        (-width / 2, height / 2),
    )
    return tuple(
        (center[0] + x * cosine - y * sine, center[1] + x * sine + y * cosine) for x, y in corners
    )  # type: ignore[return-value]


def extract_fixed_card(frame: Image, polygon: Polygon, card_size: tuple[float, float]) -> Image:
    height, width = frame.shape[:2]
    if any(not (0 <= x <= width and 0 <= y <= height) for x, y in polygon):
        raise ValueError("The complete card rectangle must be inside the frame")
    output_width, output_height = (round(side) for side in card_size)
    if min(output_width, output_height) < 16:
        raise ValueError("The card is too small")
    source = np.asarray(polygon, dtype=np.float32)
    target = np.asarray(
        ((0, 0), (output_width, 0), (output_width, output_height), (0, output_height)),
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(source, target)
    return cv2.warpPerspective(frame, matrix, (output_width, output_height))


class CardBackPattern:
    def __init__(self, image: Image, card_size: tuple[float, float]) -> None:
        height, width = image.shape[:2]
        dimensions = sorted((width, height))
        if min(dimensions) < 16 or any(
            not 0.65 <= actual / expected <= 1.35
            for actual, expected in zip(dimensions, card_size, strict=True)
        ):
            raise ValueError("Select one complete card back at the calibrated size")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if float(gray.std()) < 5:
            raise ValueError("The reference needs a visible pattern")
        self.image = image.copy()
        self.card_size = card_size
        scale = min(1.0, 320 / max(width, height))
        self._gray = cv2.resize(gray, None, fx=scale, fy=scale)
        self._sift = cv2.SIFT_create(nfeatures=500)  # type: ignore[attr-defined]
        self._keypoints, self._descriptors = self._sift.detectAndCompute(self._gray, None)

    def matches(self, frame: Image, region: Polygon) -> bool:
        points = np.asarray(region)
        left, top = np.maximum(0, np.floor(points.min(axis=0)).astype(int))
        right = min(frame.shape[1], int(np.ceil(points[:, 0].max())))
        bottom = min(frame.shape[0], int(np.ceil(points[:, 1].max())))
        if right <= left or bottom <= top:
            return False
        gray = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        # The candidate is centered on the change, so a neighboring back must
        # not suppress a newly revealed face in the same padded search region.
        center = (
            (points[:, 0].min() + points[:, 0].max()) / 2 - left,
            (points[:, 1].min() + points[:, 1].max()) / 2 - top,
        )
        if self._feature_match(gray, center):
            return True
        return self._template_match(gray, center)

    def _near_center(self, center: tuple[float, float], x: float, y: float) -> bool:
        return bool(np.hypot(x - center[0], y - center[1]) < self.card_size[0] * 0.35)

    def _feature_match(self, gray: Image, center: tuple[float, float]) -> bool:
        if self._descriptors is None:
            return False
        keypoints, descriptors = self._sift.detectAndCompute(gray, None)
        if descriptors is None or len(keypoints) < 8:
            return False
        pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(self._descriptors, descriptors, k=2)
        good = [
            pair[0]
            for pair in pairs
            if len(pair) == 2 and pair[0].distance < pair[1].distance * 0.7
        ]
        if len(good) < 8:
            return False
        source = np.asarray([self._keypoints[m.queryIdx].pt for m in good], dtype=np.float32)
        target = np.asarray([keypoints[m.trainIdx].pt for m in good], dtype=np.float32)
        matrix, mask = cv2.findHomography(source, target, cv2.RANSAC, 3)
        if matrix is None or mask is None or int(mask.sum()) < 8 or float(mask.mean()) < 0.6:
            return False
        height, width = self._gray.shape
        corners = np.asarray(
            [[[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]], dtype=np.float32
        )
        projected = cv2.perspectiveTransform(corners, matrix)[0]
        if not np.isfinite(projected).all() or not cv2.isContourConvex(projected):
            return False
        polygon: Polygon = tuple((float(p[0]), float(p[1])) for p in projected)  # type: ignore[assignment]
        if any(
            not 0.65 <= actual / expected <= 1.35
            for actual, expected in zip(polygon_dimensions(polygon), self.card_size, strict=True)
        ):
            return False
        if not self._near_center(
            center, float(projected[:, 0].mean()), float(projected[:, 1].mean())
        ):
            return False
        try:
            inverse = np.linalg.inv(matrix)
        except np.linalg.LinAlgError:
            return False
        aligned = cv2.warpPerspective(gray, inverse, (width, height))
        full_score = float(cv2.matchTemplate(aligned, self._gray, cv2.TM_CCOEFF_NORMED)[0, 0])
        if full_score >= 0.85:
            return True
        # Rotating/warping a photographed border introduces resampling errors.
        # Permit those only when the interior still matches very clearly.
        mx, my = max(1, width // 20), max(1, height // 20)
        interior = self._gray[my:-my, mx:-mx]
        if full_score < 0.7 or float(interior.std()) < 5:
            return False
        score = cv2.matchTemplate(aligned[my:-my, mx:-mx], interior, cv2.TM_CCOEFF_NORMED)
        return float(score[0, 0]) >= 0.9

    def _template_match(self, gray: Image, center: tuple[float, float]) -> bool:
        # Also support small references with too few SIFT features. Only clear,
        # near-complete matches are excluded; uncertain patterns remain eligible.
        short, long = self.card_size
        portrait = cv2.resize(self._gray, (round(short), round(long)))
        if self._gray.shape[1] > self._gray.shape[0]:
            portrait = cv2.rotate(
                cv2.resize(self._gray, (round(long), round(short))), cv2.ROTATE_90_CLOCKWISE
            )
        for turns in range(4):
            rotated = np.rot90(portrait, turns).copy()
            for scale in (0.85, 1.0, 1.15):
                template = cv2.resize(rotated, None, fx=scale, fy=scale)
                h, w = template.shape
                if h > gray.shape[0] or w > gray.shape[1]:
                    continue
                scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
                _, score, _, location = cv2.minMaxLoc(scores)
                if score >= 0.92 and self._near_center(
                    center, location[0] + w / 2, location[1] + h / 2
                ):
                    return True
        return False
