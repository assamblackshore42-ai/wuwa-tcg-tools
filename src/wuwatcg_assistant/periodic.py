"""Temporal card confirmation independent of background differences and stillness."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .recognition import Image, Polygon, RecognitionCandidate


@dataclass(slots=True)
class _Track:
    candidate: RecognitionCandidate
    first_seen: float
    last_seen: float
    consecutive: int = 1
    confirmed: bool = False
    missing_since: float | None = None
    misses: int = 0


class VisibleCardTracker:
    """Emit only newly confirmed placements; missing cards never emit results."""

    def __init__(self, card_size: tuple[float, float]) -> None:
        self.card_size = card_size
        self._tracks: list[_Track] = []

    @property
    def pending_regions(self) -> tuple[Polygon, ...]:
        return tuple(track.candidate.polygon for track in self._tracks if not track.confirmed)

    def observe(
        self, candidates: tuple[RecognitionCandidate, ...], now: float
    ) -> tuple[RecognitionCandidate, ...]:
        # Keep confirmed identities briefly through reflection/hand occlusion.
        unmatched = self._tracks.copy()
        added: list[RecognitionCandidate] = []
        for candidate in candidates:
            track = next((item for item in unmatched if self._matches(item, candidate)), None)
            if track is None:
                self._tracks.append(_Track(candidate, now, now))
                continue
            unmatched.remove(track)
            track.candidate = candidate
            track.last_seen = now
            track.missing_since = None
            track.misses = 0
            track.consecutive += 1
            if not track.confirmed and track.consecutive >= 2 and now - track.first_seen >= 0.2:
                track.confirmed = True
                added.append(candidate)
        for track in unmatched:
            track.misses += 1
            if track.missing_since is None:
                track.missing_since = now
            if not track.confirmed or (track.misses >= 3 and now - track.missing_since >= 1.5):
                self._tracks.remove(track)
        return tuple(added)

    def _matches(self, track: _Track, candidate: RecognitionCandidate) -> bool:
        if track.candidate.card.code != candidate.card.code:
            return False
        first = np.asarray(track.candidate.polygon).mean(axis=0)
        second = np.asarray(candidate.polygon).mean(axis=0)
        return bool(np.linalg.norm(first - second) < self.card_size[0] * 0.35)


def card_image_is_current(before: Image, current: Image, polygon: Polygon) -> bool:
    """Reject results for removed/covered cards without gating on nearby motion.

    Compare a blurred, brightness-normalized interior. Small camera vibration,
    exposure changes and activity outside the card do not reset confirmation.
    """
    if before.shape != current.shape:
        return False
    source = np.asarray(polygon, np.float32)
    target = np.asarray(((0, 0), (47, 0), (47, 71), (0, 71)), np.float32)
    transform = cv2.getPerspectiveTransform(source, target)
    samples = []
    for frame in (before, current):
        patch = cv2.warpPerspective(frame, transform, (48, 72))[5:-5, 4:-4]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        samples.append(blurred - np.mean(blurred))
    difference = np.abs(samples[0] - samples[1])
    # Flat fields with different brightness must not look identical after normalization.
    if np.std(samples[0]) > 8 and np.std(samples[1]) < np.std(samples[0]) * 0.4:
        return False
    return bool(np.mean(difference > 28) < 0.2)
