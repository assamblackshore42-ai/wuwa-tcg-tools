from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.card_zones import automatic_card_regions
from wuwatcg_assistant.catalog import Card, CardCatalog
from wuwatcg_assistant.periodic import VisibleCardTracker, card_image_is_current
from wuwatcg_assistant.recognition import (
    RecognitionCandidate,
    RecognitionEngine,
    RecognitionResult,
    decode_image,
)

POLYGON = ((450.0, 70.0), (550.0, 70.0), (550.0, 210.0), (450.0, 210.0))
CANDIDATE = RecognitionCandidate(
    Card("A", "A", "action", ()), Path("missing.png"), 30, 20, 18, 0.9, False, POLYGON
)


def test_startup_confirmation_new_card_priority_and_removal():
    tracker = VisibleCardTracker((100, 140))
    second = replace(
        CANDIDATE,
        card=replace(CANDIDATE.card, code="B"),
        polygon=tuple((x + 300, y) for x, y in POLYGON),
    )
    assert tracker.observe((CANDIDATE,), 0) == ()
    assert tracker.observe((CANDIDATE,), 0.25) == (CANDIDATE,)
    assert tracker.observe((CANDIDATE, second), 0.5) == ()
    assert tracker.observe((CANDIDATE, second), 0.75) == (second,)
    # Removing the new card must not promote the old one.
    assert tracker.observe((CANDIDATE,), 1) == ()
    assert tracker.observe((CANDIDATE,), 2.5) == ()
    assert tracker.observe((), 3) == ()


def test_simultaneous_placements_confirm_together_and_copies_are_distinct():
    tracker = VisibleCardTracker((100, 140))
    second = replace(CANDIDATE, polygon=tuple((x + 300, y) for x, y in POLYGON))
    assert tracker.observe((CANDIDATE, second), 0) == ()
    assert tracker.observe((CANDIDATE, second), 0.25) == (CANDIDATE, second)
    assert tracker.observe((second, CANDIDATE), 0.5) == ()


def test_missed_pending_confirmation_retries_and_occlusion_does_not_redisplay():
    tracker = VisibleCardTracker((100, 140))
    tracker.observe((CANDIDATE,), 0)
    tracker.observe((), 0.25)
    assert tracker.observe((CANDIDATE,), 0.5) == ()
    assert tracker.observe((CANDIDATE,), 0.75) == (CANDIDATE,)
    tracker.observe((), 1)
    assert tracker.observe((CANDIDATE,), 1.25) == ()
    tracker.observe((), 3)
    tracker.observe((), 3.75)
    tracker.observe((), 4.5)
    assert tracker.observe((CANDIDATE,), 4.75) == ()
    assert tracker.observe((CANDIDATE,), 5) == (CANDIDATE,)


def test_slow_scans_do_not_redisplay_a_continuously_visible_card():
    tracker = VisibleCardTracker((100, 140))
    tracker.observe((CANDIDATE,), 0)
    assert tracker.observe((CANDIDATE,), 2) == (CANDIDATE,)
    assert tracker.observe((CANDIDATE,), 4) == ()


@pytest.fixture(scope="module")
def scene():
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    cards = tuple(catalog.by_code(code) for code in ("BP01-050", "BP01-049"))
    engine = RecognitionEngine(CardCatalog(cards))
    engine.build_index()
    images = tuple(
        cv2.resize(decode_image(card.variants[0].image_path), (100, 140)) for card in cards
    )
    return engine, images


@pytest.mark.parametrize("same_code", [False, True])
def test_real_cards_are_found_without_any_difference_or_stillness(scene, same_code):
    engine, images = scene
    frame = np.full((820, 1500, 3), 35, np.uint8)
    frame[70:210, 450:550] = images[0]
    frame[70:210, 750:850] = images[0 if same_code else 1]
    # Another card outside the action area is excluded.
    frame[450:590, 750:850] = images[1]
    result = engine.recognize_visible(frame, (100, 140), automatic_card_regions((1500, 820)))
    assert result.is_confident
    assert len(result.candidates) == 2
    expected = ["BP01-050", "BP01-050" if same_code else "BP01-049"]
    assert sorted(item.card.code for item in result.candidates) == sorted(expected)


def test_freshness_ignores_surrounding_motion_but_rejects_removed_card(scene):
    _, images = scene
    frame = np.full((820, 1500, 3), 35, np.uint8)
    frame[70:210, 450:550] = images[0]
    current = frame.copy()
    current[40:270, 570:700] = 200
    assert card_image_is_current(frame, current, POLYGON)
    shifted = cv2.warpAffine(current, np.float32(((1, 0, 1), (0, 1, 1))), (1500, 820))
    assert card_image_is_current(frame, shifted, POLYGON)
    current[70:210, 450:550] = 35
    assert not card_image_is_current(frame, current, POLYGON)


def test_competing_identities_at_one_position_do_not_block_a_different_card(monkeypatch):
    engine = RecognitionEngine(CardCatalog(()))
    competitor = replace(CANDIDATE, card=replace(CANDIDATE.card, code="B"), score=29)
    separate = replace(
        CANDIDATE,
        card=replace(CANDIDATE.card, code="C"),
        score=28,
        polygon=tuple((x + 300, y) for x, y in POLYGON),
    )
    results = iter(
        (
            RecognitionResult((CANDIDATE, competitor, separate), 1, False),
            RecognitionResult((), 1, False),
        )
    )
    monkeypatch.setattr(engine, "recognize", lambda *args, **kwargs: next(results))
    result = engine.recognize_visible(
        np.zeros((820, 1500, 3), np.uint8), (100, 140), automatic_card_regions((1500, 820))
    )
    assert result.candidates == (separate,)
    assert result.is_confident
