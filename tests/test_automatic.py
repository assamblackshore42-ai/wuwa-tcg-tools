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
    assert detector.update(placed, 1.2).state == "settling"
    result = detector.update(placed, 1.6)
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
