import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector

CARD = ((80.0, 60.0), (140.0, 60.0), (140.0, 150.0), (80.0, 150.0))


def board() -> np.ndarray:
    return np.zeros((240, 320, 3), dtype=np.uint8)


def test_calibration_uses_projected_card_and_handles_rotation() -> None:
    calibration = CardCalibration.from_polygon(CARD, (320, 240))
    rotated = (CARD[1], CARD[2], CARD[3], CARD[0])
    assert calibration.card_size == (60, 90)
    assert CardCalibration.from_polygon(rotated, (320, 240)).card_size == (60, 90)
    with pytest.raises(ValueError):
        CardCalibration.from_polygon(CARD, (100, 100))


def test_placement_survives_stillness_and_emits_once() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    empty = board()
    placed = empty.copy()
    cv2.rectangle(placed, (80, 60), (140, 150), (180, 180, 180), -1)
    detector.update(empty, 0)
    detector.update(empty, 0.6)
    assert detector.update(placed, 1).state == "moving"
    assert detector.update(placed, 1.24).state == "settling"
    result = detector.update(placed, 1.25)
    assert result.state == "changed"
    assert len(result.regions) == 1
    region = result.regions[0]
    assert region[0][0] <= 80 and region[2][0] >= 140
    assert region[0][1] <= 60 and region[2][1] >= 150
    assert detector.update(placed, 2).regions == ()


def test_passing_hand_without_remaining_change_is_ignored() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    empty = board()
    hand = empty.copy()
    hand[20:130, 20:230] = 160
    detector.update(empty, 0)
    detector.update(empty, 0.6)
    detector.update(hand, 1)
    detector.update(empty, 1.2)
    assert detector.update(empty, 2).regions == ()


def test_global_change_and_resolution_change_require_recalibration() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(board(), 0)
    detector.update(board(), 0.6)
    bright = np.full_like(board(), 200)
    detector.update(bright, 1)
    assert detector.update(bright, 2).state == "recalibrate"
    assert detector.update(np.zeros((480, 640, 3), dtype=np.uint8), 3).state == "recalibrate"


def test_stationary_sensor_noise_does_not_trigger_a_card() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(board(), 0)
    noisy = np.random.default_rng(4).integers(0, 15, board().shape, dtype=np.uint8)
    assert detector.update(noisy, 1).state == "watching"


def settled_change(before: np.ndarray, after: np.ndarray):
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(before, 0)
    detector.update(before, 0.6)
    detector.update(after, 1)
    return detector.update(after, 1.6)


def test_stationary_arm_is_rejected_before_expanding_the_roi() -> None:
    before = np.full_like(board(), (70, 100, 120))
    after = before.copy()
    cv2.rectangle(after, (30, 15), (95, 225), (110, 160, 205), -1)
    assert settled_change(before, after).regions == ()


def test_round_hand_sized_change_is_not_a_card_candidate() -> None:
    before = np.full_like(board(), 60)
    after = before.copy()
    cv2.ellipse(after, (140, 120), (35, 50), 0, 0, 360, (120, 165, 205), -1)
    assert settled_change(before, after).regions == ()


def test_soft_shadow_preserving_background_texture_is_ignored() -> None:
    before = np.random.default_rng(8).integers(130, 160, board().shape, dtype=np.uint8)
    shadow = np.zeros(before.shape[:2], dtype=np.float32)
    shadow[55:155, 75:145] = 0.5
    shadow = cv2.GaussianBlur(shadow, (0, 0), 12)
    after = (before * (1 - shadow[:, :, None])).astype(np.uint8)
    result = settled_change(before, after)
    assert result.changed_ratio > 0
    assert result.regions == ()


def test_rotated_card_survives_shape_filtering() -> None:
    before = np.full_like(board(), 60)
    after = before.copy()
    corners = cv2.boxPoints(((150, 120), (60, 90), 32)).astype(np.int32)
    cv2.fillConvexPoly(after, corners, (180, 200, 160))
    assert len(settled_change(before, after).regions) == 1


def test_dark_card_artwork_is_not_suppressed_as_a_shadow() -> None:
    before = np.full_like(board(), 180)
    after = before.copy()
    after[60:150, 80:140] = (20, 30, 40)
    cv2.line(after, (85, 70), (135, 140), (100, 150, 50), 12)
    cv2.circle(after, (105, 105), 15, (190, 30, 20), -1)
    assert len(settled_change(before, after).regions) == 1
