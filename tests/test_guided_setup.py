from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.card_back import CardBackMode
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.guided_setup import GuidedSetup, SetupStage
from wuwatcg_assistant.recognition import RecognitionCandidate, RecognitionResult, decode_image

REGION = ((280.0, 180.0), (360.0, 180.0), (360.0, 300.0), (280.0, 300.0))
EMPTY = RecognitionResult((), 1, False)


@pytest.fixture
def scene():
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    card = catalog.by_code("BP01-050")
    frame = np.full((480, 640, 3), 35, np.uint8)
    frame[180:300, 280:360] = cv2.resize(decode_image(card.variants[0].image_path), (80, 120))
    candidate = RecognitionCandidate(
        card, card.variants[0].image_path, 30, 20, 18, 0.9, False, REGION
    )
    return frame, RecognitionResult((candidate,), 1, True)


def register_front(setup, frame, result):
    setup.observe(frame, 0)
    assert setup.request(frame, 0.5) is None
    for now in (1.0, 1.7):
        setup.observe(frame, now)
        request = setup.request(frame, now)
        assert request is not None
        setup.complete(request, result)
    assert setup.stage == SetupStage.BACK


def back_frame(frame, patterned=False):
    result = frame.copy()
    sample = np.full((120, 80, 3), (150, 70, 45), np.uint8)
    if patterned:
        sample[:] = np.random.default_rng(14).integers(40, 230, sample.shape, np.uint8)
        sample = cv2.GaussianBlur(sample, (5, 5), 0)
        cv2.putText(sample, "BACK", (5, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (10, 10, 10), 2)
        cv2.rectangle(sample, (0, 0), (79, 119), (240, 240, 240), 2)
    result[180:300, 280:360] = sample
    return result


@pytest.mark.parametrize("patterned", [True, False])
def test_back_waits_for_explicit_capture_and_selects_mode(scene, patterned):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    register_front(setup, frame, result)
    back = back_frame(frame, patterned)
    for now in (2.0, 3.0, 4.0):
        setup.observe(back, now)
        assert setup.request(back, now) is None
    assert setup.stage == SetupStage.BACK
    assert setup.pattern is None
    assert setup.back_capture_region == REGION
    setup.capture_back(back)
    assert setup.stage == SetupStage.READY
    assert setup.back_region == REGION
    assert setup.pattern.mode == (CardBackMode.PATTERNED if patterned else CardBackMode.SOLID)
    assert np.array_equal(setup.pattern.image, back[180:300, 280:360])
    assert setup.request(back, 5) is None


def test_capture_does_not_require_automatic_outline_or_matching(scene):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    register_front(setup, frame, result)
    # A solid reference can be captured even with no visible table/card boundary.
    # The conservative edge checks remain in the later exclusion matcher.
    same_color = np.full_like(frame, (150, 70, 45))
    setup.capture_back(same_color)
    assert setup.stage == SetupStage.READY
    assert setup.pattern.mode == CardBackMode.SOLID
    assert not setup.pattern.matches(same_color, setup.back_region)


def test_capture_requires_front_registration_and_matching_camera_resolution(scene):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    with pytest.raises(ValueError):
        setup.capture_back(frame)
    register_front(setup, frame, result)
    with pytest.raises(ValueError):
        setup.capture_back(np.zeros((720, 1280, 3), np.uint8))
    assert setup.stage == SetupStage.BACK
    assert setup.pattern is None


def test_motion_and_failed_recognition_reset_confirmation_and_reject_stale_result(scene):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    setup.observe(frame, 0)
    first = setup.request(frame, 1)
    moved = frame.copy()
    moved[100:200, 200:300] = 220
    setup.observe(moved, 1.1)
    setup.complete(first, result)
    assert setup.stage == SetupStage.FRONT
    setup.observe(frame, 2)
    setup.observe(frame, 3)
    setup.complete(setup.request(frame, 3), result)
    assert setup.stage == SetupStage.FRONT
    setup.complete(setup.request(frame, 4), EMPTY)
    setup.complete(setup.request(frame, 5), result)
    assert setup.stage == SetupStage.FRONT


def test_resolution_change_requires_new_setup(scene):
    frame, _ = scene
    setup = GuidedSetup((640, 480))
    setup.observe(frame, 0)
    with pytest.raises(ValueError):
        setup.observe(np.zeros((720, 1280, 3), np.uint8), 1)


def test_duplicate_completion_cannot_count_as_two_observations(scene):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    setup.observe(frame, 0)
    request = setup.request(frame, 1)
    setup.complete(request, result)
    setup.complete(request, result)
    assert setup.stage == SetupStage.FRONT
    setup.complete(setup.request(frame, 2), result)
    assert setup.stage == SetupStage.BACK


@pytest.mark.parametrize("angle", [-27, 27, 90])
@pytest.mark.parametrize("patterned", [True, False])
def test_card_can_be_registered_when_rotated_in_the_guide(scene, angle, patterned):
    frame, result = scene
    matrix = cv2.getRotationMatrix2D((320, 240), angle, 1)
    rotated = cv2.warpAffine(frame, matrix, (640, 480), borderValue=(35, 35, 35))
    points = cv2.transform(np.asarray([REGION], np.float32), matrix)[0]
    polygon = tuple((float(x), float(y)) for x, y in points)
    recognition = replace(result, candidates=(replace(result.primary, polygon=polygon),))
    setup = GuidedSetup((640, 480))
    register_front(setup, rotated, recognition)
    assert setup.back_capture_region == pytest.approx(np.asarray(REGION))
    # The back is placed upright in the fixed calibrated frame, independently
    # of the orientation used to register the front.
    setup.capture_back(back_frame(frame, patterned))
    assert setup.stage == SetupStage.READY
