from pathlib import Path

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.card_back import CardBackMode, CardBackPattern
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import decode_image

COLOR = (150, 70, 45)
REGION = ((150.0, 75.0), (250.0, 75.0), (250.0, 225.0), (150.0, 225.0))


def solid_pattern(color=COLOR):
    return CardBackPattern(np.full((150, 100, 3), color, np.uint8), (100, 150), CardBackMode.SOLID)


def card_frame(color=COLOR):
    frame = np.full((300, 400, 3), 35, np.uint8)
    frame[75:225, 150:250] = color
    return frame


@pytest.mark.parametrize("angle", [0, 27, 90, 180, -45])
@pytest.mark.parametrize("color", [COLOR, (10, 10, 10), (230, 230, 230)])
def test_solid_back_matches_all_four_visible_edges_at_various_angles(angle, color):
    frame = card_frame(color)
    matrix = cv2.getRotationMatrix2D((200, 150), angle, 1)
    frame = cv2.warpAffine(frame, matrix, (400, 300), borderValue=(35, 35, 35))
    # The region may be a larger motion crop or an exact known-back footprint.
    region = ((80.0, 30.0), (320.0, 30.0), (320.0, 270.0), (80.0, 270.0))
    assert solid_pattern(color).matches(frame, region)


def test_reference_mode_preserves_patterned_validation_and_rejects_nonuniform_solid():
    sample = np.full((150, 100, 3), COLOR, np.uint8)
    with pytest.raises(ValueError, match="visible pattern"):
        CardBackPattern(sample, (100, 150))
    cv2.circle(sample, (50, 75), 25, (220, 220, 220), -1)
    with pytest.raises(ValueError, match="uniform color"):
        CardBackPattern(sample, (100, 150), CardBackMode.SOLID)
    with pytest.raises(ValueError, match="calibrated size"):
        CardBackPattern(sample, (40, 60), CardBackMode.SOLID)


def test_solid_color_tolerates_small_noise_and_brightness_drift():
    frame = card_frame()
    noise = np.random.default_rng(14).integers(-2, 3, (150, 100, 3))
    frame[75:225, 150:250] = np.clip(np.asarray(COLOR) + 7 + noise, 0, 255)
    assert solid_pattern().matches(frame, REGION)


def test_minimum_size_reference_handles_a_slightly_smaller_card():
    pattern = CardBackPattern(np.full((24, 16, 3), COLOR, np.uint8), (16, 24), CardBackMode.SOLID)
    frame = np.full((100, 100, 3), 35, np.uint8)
    frame[39:62, 43:58] = COLOR
    region = ((42.0, 38.0), (58.0, 38.0), (58.0, 62.0), (42.0, 62.0))
    assert pattern.matches(frame, region)


@pytest.mark.parametrize(
    "case",
    [
        "same_color_table",
        "oversized",
        "undersized",
        "wrong_color",
        "artwork",
        "glare",
        "occlusion",
        "ellipse",
        "neighbor",
        "offscreen",
        "low_contrast",
    ],
)
def test_uncertain_or_incorrect_backs_are_not_excluded(case):
    frame = card_frame()
    region = REGION
    if case == "same_color_table":
        frame[:] = COLOR
    elif case == "oversized":
        frame[50:250, 125:275] = COLOR
    elif case == "undersized":
        frame[:] = 35
        frame[100:200, 170:230] = COLOR
    elif case == "wrong_color":
        frame[75:225, 150:250] = (40, 60, 150)
    elif case in ("artwork", "glare"):
        cv2.circle(frame, (200, 150), 15, (230, 230, 230), -1)
    elif case == "occlusion":
        frame[75:140, 140:260] = (80, 120, 190)
    elif case == "ellipse":
        frame[:] = 35
        cv2.ellipse(frame, (200, 150), (50, 75), 0, 0, 360, COLOR, -1)
    elif case == "neighbor":
        region = ((190.0, 30.0), (400.0, 30.0), (400.0, 270.0), (190.0, 270.0))
    elif case == "offscreen":
        frame[:] = 35
        frame[75:225, :100] = COLOR
        region = ((0.0, 75.0), (100.0, 75.0), (100.0, 225.0), (0.0, 225.0))
    elif case == "low_contrast":
        frame[:] = COLOR
        frame[75:225, 150:250] = np.asarray(COLOR) + 3
    assert not solid_pattern().matches(frame, region)


def test_similarly_colored_real_card_is_not_excluded():
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    sample = cv2.resize(
        decode_image(catalog.by_code("BP01-050").variants[0].image_path), (100, 150)
    )
    color = tuple(int(x) for x in np.median(sample.reshape(-1, 3), axis=0))
    frame = card_frame()
    frame[75:225, 150:250] = sample
    assert not solid_pattern(color).matches(frame, REGION)


@pytest.mark.parametrize("already_on_board", [False, True])
def test_solid_back_is_ignored_and_flip_is_proposed_even_without_outline_change(already_on_board):
    pattern = solid_pattern()
    detector = MotionDetector(
        CardCalibration((400, 300), (100, 150)),
        back_pattern=pattern,
        known_backs=(REGION,) if already_on_board else (),
    )
    empty = np.full((300, 400, 3), 35, np.uint8)
    back = card_frame()
    detector.update(back if already_on_board else empty, 0)
    detector.update(back if already_on_board else empty, 0.3)
    detector.update(back, 1)
    assert detector.update(back, 1.3).proposals == ()
    assert detector._back_regions
    front = back.copy()
    cv2.circle(front, (200, 150), 30, (230, 230, 230), -1)
    detector.update(front, 2)
    event = detector.update(front, 2.3)
    assert len(event.proposals) == 1
    assert not detector.update(front, 3).proposals


def test_same_color_artwork_still_reaches_recognition():
    detector = MotionDetector(CardCalibration((400, 300), (100, 150)), back_pattern=solid_pattern())
    empty = np.full((300, 400, 3), 35, np.uint8)
    front = card_frame()
    cv2.putText(front, "FRONT", (155, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 220, 220), 2)
    detector.update(empty, 0)
    detector.update(empty, 0.3)
    detector.update(front, 1)
    assert detector.update(front, 1.3).proposals
