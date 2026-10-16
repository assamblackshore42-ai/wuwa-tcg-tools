import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.card_back import CardBackPattern, extract_fixed_card, fixed_card_polygon
from wuwatcg_assistant.recognition import polygon_dimensions


def back_image(seed=4):
    image = np.random.default_rng(seed).integers(50, 240, (150, 100, 3), dtype=np.uint8)
    image = cv2.GaussianBlur(image, (5, 5), 0)
    cv2.rectangle(image, (1, 1), (98, 148), (230, 220, 200), 3)
    cv2.putText(image, "BACK", (5, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (20, 30, 50), 2)
    return image


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
def test_back_matches_in_padded_region_with_rotation(turns):
    sample = back_image()
    pattern = CardBackPattern(sample, (100, 150))
    rotated = np.rot90(sample, turns).copy()
    height, width = rotated.shape[:2]
    frame = np.full((300, 400, 3), 30, dtype=np.uint8)
    frame[
        150 - height // 2 : 150 - height // 2 + height, 200 - width // 2 : 200 - width // 2 + width
    ] = rotated
    region = ((100.0, 50.0), (300.0, 50.0), (300.0, 250.0), (100.0, 250.0))
    assert pattern.matches(frame, region)


def test_wrong_size_and_blank_reference_are_rejected():
    with pytest.raises(ValueError):
        CardBackPattern(back_image(), (40, 60))
    with pytest.raises(ValueError):
        CardBackPattern(np.zeros((150, 100, 3), np.uint8), (100, 150))


def test_textured_back_matches_with_small_rotation_and_dimmer_lighting():
    sample = back_image()
    pattern = CardBackPattern(sample, (100, 150))
    frame = np.full((300, 400, 3), 30, dtype=np.uint8)
    frame[75:225, 150:250] = sample
    matrix = cv2.getRotationMatrix2D((200, 150), 27, 1)
    rotated = cv2.warpAffine(frame, matrix, (400, 300), borderValue=(30, 30, 30))
    dimmed = (rotated * 0.8).astype(np.uint8)
    region = ((80.0, 30.0), (320.0, 30.0), (320.0, 270.0), (80.0, 270.0))
    assert pattern.matches(dimmed, region)


def test_neighboring_back_does_not_hide_a_face_in_the_same_roi():
    pattern = CardBackPattern(back_image(), (100, 150))
    frame = np.full((300, 500, 3), 30, dtype=np.uint8)
    frame[75:225, 50:150] = back_image()
    frame[75:225, 210:310] = back_image(30)
    region = ((30.0, 50.0), (490.0, 50.0), (490.0, 250.0), (30.0, 250.0))
    assert not pattern.matches(frame, region)


def test_back_is_background_but_flipping_at_same_position_triggers_detection():
    sample = back_image()
    pattern = CardBackPattern(sample, (100, 150))
    polygon = ((150.0, 75.0), (250.0, 75.0), (250.0, 225.0), (150.0, 225.0))
    calibration = CardCalibration.from_polygon(polygon, (400, 300))
    detector = MotionDetector(calibration, back_pattern=pattern)
    empty = np.full((300, 400, 3), 30, dtype=np.uint8)
    detector.update(empty, 0)
    detector.update(empty, 0.3)
    face_down = empty.copy()
    face_down[75:225, 150:250] = sample
    detector.update(face_down, 1)
    assert detector.update(face_down, 1.3).regions == ()
    assert detector.update(face_down, 1.6).regions == ()
    face_up = empty.copy()
    face_up[75:225, 150:250] = (220, 230, 240)
    cv2.circle(face_up, (200, 150), 25, (20, 30, 40), -1)
    detector.update(face_up, 2)
    assert len(detector.update(face_up, 2.3).regions) == 1
    assert detector.update(face_up, 2.6).regions == ()


def test_registered_back_already_on_board_can_reveal_only_inside_its_border():
    sample = back_image()
    pattern = CardBackPattern(sample, (100, 150))
    polygon = ((150.0, 75.0), (250.0, 75.0), (250.0, 225.0), (150.0, 225.0))
    calibration = CardCalibration.from_polygon(polygon, (400, 300))
    detector = MotionDetector(calibration, back_pattern=pattern, known_backs=(polygon,))
    frame = np.full((300, 400, 3), 30, dtype=np.uint8)
    frame[75:225, 150:250] = sample
    detector.update(frame, 0)
    assert detector.update(frame, 0.3).regions == ()
    revealed = frame.copy()
    cv2.circle(revealed, (200, 150), 32, (240, 245, 250), -1)
    detector.update(revealed, 1)
    result = detector.update(revealed, 1.3)
    assert result.regions == (polygon,)
    assert detector.update(revealed, 1.6).regions == ()


@pytest.mark.parametrize("angle", [0, 27, 90, 180, -45])
def test_fixed_rectangle_keeps_calibrated_size_when_rotated(angle):
    polygon = fixed_card_polygon((200, 150), (100, 150), angle)
    assert polygon_dimensions(polygon) == pytest.approx((100, 150))
    assert np.mean(polygon, axis=0) == pytest.approx((200, 150))


def test_rotated_capture_is_rectified_without_background_margins():
    sample = back_image()
    frame = np.full((300, 400, 3), 30, dtype=np.uint8)
    frame[75:225, 150:250] = sample
    matrix = cv2.getRotationMatrix2D((200, 150), -27, 1)
    rotated = cv2.warpAffine(frame, matrix, (400, 300), borderValue=(30, 30, 30))
    polygon = fixed_card_polygon((200, 150), (100, 150), 27)
    capture = extract_fixed_card(rotated, polygon, (100, 150))
    assert capture.shape == sample.shape
    assert np.mean(np.abs(capture[6:-6, 6:-6].astype(float) - sample[6:-6, 6:-6])) < 5
    with pytest.raises(ValueError):
        extract_fixed_card(frame, fixed_card_polygon((5, 5), (100, 150), 0), (100, 150))
