from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.card_back import (
    CardBackMode,
    CardBackPattern,
    extract_fixed_card,
    fixed_card_polygon,
)
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionEngine, decode_image
from wuwatcg_assistant.ui import MainWindow


@pytest.mark.parametrize("angle", [0, 27, 90])
def test_narrow_rotated_crop_identifies_new_card_next_to_existing_card(angle) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets" / "cards"
    catalog = CardCatalog.load(assets)
    first, second = (catalog.by_code(code) for code in ("BP01-050", "BP01-049"))
    engine = RecognitionEngine(CardCatalog((first, second)))
    engine.build_index()
    first_image = decode_image(first.variants[0].image_path)
    height = round(first_image.shape[0] * 150 / first_image.shape[1])
    before = np.full((480, 800, 3), 35, dtype=np.uint8)
    before[140 : 140 + height, 125:275] = cv2.resize(first_image, (150, height))
    manual = engine.recognize(before, (200.0, 200.0))
    assert manual.is_confident
    calibration = CardCalibration.from_polygon(manual.primary.polygon, (800, 480))
    detector = MotionDetector(calibration)
    detector.update(before, 0)
    detector.update(before, 0.3)
    image = decode_image(second.variants[0].image_path)
    h, w = image.shape[:2]
    polygon = fixed_card_polygon((390.0, 240.0), (150, height), angle)
    matrix = cv2.getPerspectiveTransform(
        np.array(((0, 0), (w - 1, 0), (w - 1, h - 1), (0, h - 1)), np.float32),
        np.array(polygon, np.float32),
    )
    warped = cv2.warpPerspective(image, matrix, (800, 480))
    footprint = np.zeros(before.shape[:2], np.uint8)
    cv2.fillConvexPoly(footprint, np.array(polygon, np.int32), 255)
    after = before.copy()
    after[footprint > 0] = warped[footprint > 0]
    detector.update(after, 1)
    event = detector.update(after, 1.3)
    assert len(event.proposals) == 1
    proposal = event.proposals[0]
    search = proposal.recognition_regions[0]
    assert (
        cv2.contourArea(np.array(search, np.float32))
        < cv2.contourArea(np.array(proposal.still_region, np.float32)) * 0.85
    )
    result = engine.recognize(
        after,
        None,
        region=search,
        card_size=calibration.card_size,
        change_mask=event.change_mask,
    )
    assert result.is_confident
    assert result.primary.card.code == second.code


@pytest.mark.parametrize("zones_visible", [True, False])
def test_changed_region_recognizes_new_card_and_ignores_unchanged_neighbor(
    qtbot, zones_visible
) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets" / "cards"
    catalog = CardCatalog.load(assets)
    first = catalog.by_code("BP01-050")
    second = catalog.by_code("BP01-049")
    engine = RecognitionEngine(CardCatalog((first, second)))
    engine.build_index()
    first_image = decode_image(first.variants[0].image_path)
    height = round(first_image.shape[0] * 150 / first_image.shape[1])
    first_image = cv2.resize(first_image, (150, height))
    second_image = cv2.resize(decode_image(second.variants[0].image_path), (150, height))
    before = np.full((480, 800, 3), 35, dtype=np.uint8)
    before[100 : 100 + height, 40:190] = first_image
    manual = engine.recognize(before, (115.0, 150.0))
    assert manual.is_confident
    calibration = CardCalibration.from_polygon(manual.primary.polygon, (800, 480))
    detector = MotionDetector(calibration)
    detector.update(before, 0)
    detector.update(before, 0.6)

    after = before.copy()
    after[200 : 200 + height, 500:650] = second_image
    assert detector.update(after, 1).state == "moving"
    event = detector.update(after, 1.6)
    assert len(event.regions) == 1
    result = engine.recognize(
        after,
        None,
        region=event.regions[0],
        card_size=calibration.card_size,
        change_mask=event.change_mask,
    )
    assert result.is_confident
    assert result.primary.card.code == second.code
    # Cropping must preserve camera coordinates in the returned polygon.
    assert abs(min(point[0] for point in result.primary.polygon) - 500) < 10

    # The same difference after removing that card must not select the old card
    # elsewhere, even if both positions lie within the proposed ROI.
    whole_view = ((0.0, 0.0), (800.0, 0.0), (800.0, 480.0), (0.0, 480.0))
    removed = engine.recognize(
        before,
        None,
        region=whole_view,
        card_size=calibration.card_size,
        change_mask=event.change_mask,
    )
    assert removed.primary is None

    # Exercise real Qt worker completion as well as the detector/engine contract.
    window = MainWindow(engine.catalog, build_index=False)
    window._video.set_card_zones_visible(zones_visible)
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    window._latest_frame = before
    window._on_recognition_completed(window._request_id, manual)
    window._apply_calibration(
        CardCalibration.from_polygon(
            manual.primary.polygon, (window._latest_frame.shape[1], window._latest_frame.shape[0])
        )
    )
    for action in window._recognition_zone_actions.values():
        action.setChecked(True)
    window._auto_mode.setCurrentIndex(2)
    with patch("wuwatcg_assistant.ui.time.monotonic", return_value=10) as clock:
        for now in (10, 10.3):
            clock.return_value = now
            window._on_frame(before)
            qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._candidates[0].card.code == first.code
        clock.return_value = 11
        window._on_frame(after)
        arm = after.copy()
        arm[20:180, 270:305] = (100, 160, 200)
        clock.return_value = 11.06
        window._on_frame(arm)
        qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._tracker.pending_regions
        assert window._candidates[0].card.code == first.code
        clock.return_value = 11.3
        arm = after.copy()
        arm[20:180, 310:345] = (100, 160, 200)
        window._on_frame(arm)
        qtbot.waitUntil(lambda: window._auto_status_key == "auto_confirmed", timeout=10_000)
    assert window._candidates[0].card.code == second.code
    window.close()


@pytest.mark.parametrize("back_mode", [CardBackMode.PATTERNED, CardBackMode.SOLID])
def test_registered_back_is_ignored_until_real_card_is_revealed_in_place(qtbot, back_mode) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets" / "cards"
    card = CardCatalog.load(assets).by_code("BP01-050")
    engine = RecognitionEngine(CardCatalog((card,)))
    engine.build_index()
    image = decode_image(card.variants[0].image_path)
    height = round(image.shape[0] * 150 / image.shape[1])
    face_up = np.full((480, 640, 3), 30, dtype=np.uint8)
    face_up[100 : 100 + height, 250:400] = cv2.resize(image, (150, height))
    manual = engine.recognize(face_up, (325.0, 150.0))
    assert manual.is_confident
    face_down = face_up.copy()
    face_down[100 : 100 + height, 250:400] = np.random.default_rng(3).integers(
        45, 230, (height, 150, 3), dtype=np.uint8
    )
    if back_mode == CardBackMode.SOLID:
        face_down[100 : 100 + height, 250:400] = (150, 70, 45)
    window = MainWindow(engine.catalog, build_index=False)
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    window._latest_frame = face_up
    window._on_recognition_completed(window._request_id, manual)
    window._apply_calibration(
        CardCalibration.from_polygon(
            manual.primary.polygon, (window._latest_frame.shape[1], window._latest_frame.shape[0])
        )
    )
    window._latest_frame = face_down
    region = (
        (250.0, 100.0),
        (400.0, 100.0),
        (400.0, float(100 + height)),
        (250.0, float(100 + height)),
    )
    sample = extract_fixed_card(face_down, region, window._calibration.card_size)
    window._register_card_back(
        CardBackPattern(sample, window._calibration.card_size, back_mode), region
    )
    assert window._back_pattern is not None
    assert window._back_pattern.mode == back_mode
    for action in window._recognition_zone_actions.values():
        action.setChecked(True)
    window._auto_mode.setCurrentIndex(2)
    with (
        patch("wuwatcg_assistant.ui.time.monotonic", return_value=10) as clock,
        patch.object(window, "_display_recognition", wraps=window._display_recognition) as display,
    ):
        for now in (10, 10.3):
            clock.return_value = now
            window._on_frame(face_down)
            qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        display.assert_not_called()
        clock.return_value = 11
        window._on_frame(face_up)
        qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._tracker.pending_regions
        display.assert_not_called()
        clock.return_value = 11.3
        window._on_frame(face_up)
        qtbot.waitUntil(lambda: window._auto_status_key == "auto_confirmed", timeout=10_000)
        display.assert_called_once()
    assert window._candidates[0].card.code == card.code
    window.close()
