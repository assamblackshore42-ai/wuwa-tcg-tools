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
def test_front_then_back_requires_separate_stable_confirmations_and_selects_mode(scene, patterned):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    register_front(setup, frame, result)
    back = back_frame(frame, patterned)
    setup.observe(back, 2)
    assert setup.request(back, 2.5) is None
    for now in (3.0, 3.7):
        setup.observe(back, now)
        request = setup.request(back, now)
        assert request is not None
        setup.complete(request, EMPTY)
        if now == 3:
            assert setup.stage == SetupStage.BACK
    assert setup.stage == SetupStage.READY
    assert setup.calibration.card_size == (80, 120)
    assert setup.pattern.mode == (CardBackMode.PATTERNED if patterned else CardBackMode.SOLID)
    assert setup.pattern.matches(back, setup.back_region)
    assert setup.request(back, 5) is None


def test_unchanged_face_or_another_recognized_face_is_never_registered_as_back(scene):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    register_front(setup, frame, result)
    for now in (3.0, 4.0, 5.0):
        setup.observe(frame, now)
        setup.complete(setup.request(frame, now), EMPTY)
    assert setup.stage == SetupStage.BACK
    back = back_frame(frame)
    setup.observe(back, 6)
    for now in (7.0, 8.0):
        setup.observe(back, now)
        setup.complete(setup.request(back, now), result)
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


@pytest.mark.parametrize("case", ["empty", "wrong_size", "occluded", "off_position", "same_table"])
def test_non_card_or_uncertain_back_does_not_complete_required_setup(scene, case):
    frame, result = scene
    setup = GuidedSetup((640, 480))
    register_front(setup, frame, result)
    after = back_frame(frame)
    if case == "empty":
        after[:] = 35
    elif case == "wrong_size":
        after[150:330, 250:390] = (150, 70, 45)
    elif case == "occluded":
        cv2.circle(after, (320, 180), 45, (110, 150, 200), -1)
    elif case == "off_position":
        after[:] = 35
        after[180:300, 380:460] = (150, 70, 45)
    elif case == "same_table":
        after[:] = (150, 70, 45)
    setup.observe(after, 2)
    for now in (3.0, 4.0):
        setup.observe(after, now)
        setup.complete(setup.request(after, now), EMPTY)
    assert setup.stage == SetupStage.BACK
    assert setup.pattern is None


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
    back = cv2.warpAffine(
        back_frame(frame, patterned), matrix, (640, 480), borderValue=(35, 35, 35)
    )
    setup.observe(back, 2)
    for now in (3.0, 4.0):
        setup.observe(back, now)
        setup.complete(setup.request(back, now), EMPTY)
    assert setup.stage == SetupStage.READY
