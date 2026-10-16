import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector, _card_search_regions
from wuwatcg_assistant.card_back import fixed_card_polygon
from wuwatcg_assistant.recognition import polygon_dimensions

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
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(before, 0)
    detector.update(before, 0.3)
    result = detector.update(after, 1)
    assert result.changed_ratio > 0
    assert result.regions == ()
    assert detector.update(after, 1.6).regions == ()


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


def test_card_settles_while_distant_arm_keeps_moving() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    empty = board()
    detector.update(empty, 0)
    detector.update(empty, 0.3)
    placed = empty.copy()
    placed[60:150, 80:140] = 180
    detector.update(placed, 1)
    revision = detector.region_revision(CARD)
    for now, x in ((1.1, 230), (1.2, 260), (1.26, 235)):
        moving_arm = placed.copy()
        moving_arm[20:210, x : x + 25] = (100, 160, 200)
        result = detector.update(moving_arm, now)
    assert result.state == "changed"
    assert len(result.regions) == 1
    assert detector.is_region_still(result.regions[0])
    assert detector.region_revision(CARD) == revision
    assert not detector.is_region_still(
        ((225.0, 0.0), (310.0, 0.0), (310.0, 230.0), (225.0, 230.0))
    )
    assert detector.update(moving_arm, 1.6).regions == ()


def test_only_the_card_that_stops_is_emitted_and_other_background_is_preserved() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    empty = board()
    detector.update(empty, 0)
    detector.update(empty, 0.3)
    for now, x in ((1.0, 220), (1.1, 225), (1.2, 220), (1.26, 225)):
        frame = empty.copy()
        frame[60:150, 40:100] = 180
        frame[60:150, x : x + 60] = (120, 180, 220)
        result = detector.update(frame, now)
    assert len(result.regions) == 1
    assert result.regions[0][2][0] < 180
    later = detector.update(frame, 1.52)
    assert len(later.regions) == 1
    assert later.regions[0][0][0] > 180
    assert detector.update(frame, 1.9).regions == ()


def test_motion_inside_card_changes_its_revision_and_restarts_its_settle_time() -> None:
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    empty = board()
    detector.update(empty, 0)
    placed = empty.copy()
    placed[60:150, 80:140] = 180
    detector.update(placed, 1)
    version = detector.region_revision(CARD)
    moved = empty.copy()
    moved[65:155, 85:145] = 180
    detector.update(moved, 1.2)
    assert detector.region_revision(CARD) > version
    assert detector.update(moved, 1.3).regions == ()
    assert detector.update(moved, 1.46).regions


def test_original_changes_stay_separate_when_only_their_neighborhoods_overlap() -> None:
    before = board()
    after = before.copy()
    after[60:150, 40:100] = (120, 180, 220)
    after[60:150, 115:175] = (180, 220, 120)
    result = settled_change(before, after)
    assert len(result.proposals) == 2
    first, second = sorted(result.proposals, key=lambda p: np.mean(p.change_region, axis=0)[0])
    assert max(p[0] for p in first.change_region) < min(p[0] for p in second.change_region)
    assert max(p[0] for p in first.still_region) > min(p[0] for p in second.still_region)
    assert cv2.contourArea(np.array(first.change_region, np.float32)) < cv2.contourArea(
        np.array(first.still_region, np.float32)
    )


@pytest.mark.parametrize("angle", [0, 27, 90, -45])
def test_search_region_uses_card_orientation_and_small_per_side_margins(angle) -> None:
    change = fixed_card_polygon((150, 120), (60, 90), angle)
    regions = _card_search_regions(change, (60, 90))
    assert len(regions) == 1
    assert polygon_dimensions(regions[0]) == pytest.approx((72, 108), abs=0.01)
    for point in change:
        assert cv2.pointPolygonTest(np.array(regions[0], np.float32), point, False) >= 0
    assert np.mean(regions[0], axis=0) == pytest.approx((150, 120))


def test_partial_difference_tries_positions_that_cover_the_complete_card() -> None:
    angle = 27
    radians = np.deg2rad(angle)
    dx, dy = -12.5, -17.5
    partial_center = (
        150 + dx * np.cos(radians) - dy * np.sin(radians),
        120 + dx * np.sin(radians) + dy * np.cos(radians),
    )
    partial = fixed_card_polygon(partial_center, (35, 55), angle)
    full_card = fixed_card_polygon((150, 120), (60, 90), angle)
    regions = _card_search_regions(partial, (60, 90))
    assert len(regions) == 9
    assert any(
        all(
            cv2.pointPolygonTest(np.array(region, np.float32), point, False) >= 0
            for point in full_card
        )
        for region in regions
    )
