from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionEngine, decode_image
from wuwatcg_assistant.ui import MainWindow


def test_changed_region_recognizes_new_card_and_ignores_unchanged_neighbor(qtbot) -> None:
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
    after[100 : 100 + height, 500:650] = second_image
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
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    window._latest_frame = before
    window._manual_frame_size = (800, 480)
    window._on_recognition_completed(window._request_id, manual)
    window._calibrate_card()
    window._auto_mode.setCurrentIndex(2)
    with patch("wuwatcg_assistant.ui.time.monotonic", return_value=10) as clock:
        window._on_frame(before)
        clock.return_value = 10.6
        window._on_frame(before)
        clock.return_value = 11
        window._on_frame(after)
        clock.return_value = 11.6
        window._on_frame(after)
        # Keep a distant arm moving during both real Qt recognition passes.
        arm = after.copy()
        arm[20:180, 270:305] = (100, 160, 200)
        clock.return_value = 11.66
        window._on_frame(arm)
        qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._auto_previous.card.code == second.code
        assert window._candidates[0].card.code == first.code
        clock.return_value = 12
        arm = after.copy()
        arm[20:180, 310:345] = (100, 160, 200)
        window._on_frame(arm)
        qtbot.waitUntil(lambda: window._auto_status_key == "auto_confirmed", timeout=10_000)
    assert window._candidates[0].card.code == second.code
    window.close()


def test_registered_back_is_ignored_until_real_card_is_revealed_in_place(qtbot) -> None:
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
    window = MainWindow(engine.catalog, build_index=False)
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    window._latest_frame = face_up
    window._manual_frame_size = (640, 480)
    window._on_recognition_completed(window._request_id, manual)
    window._calibrate_card()
    window._latest_frame = face_down
    window._back_button.click()
    window._recognize_region(
        ((250.0, 100.0), (400.0, 100.0), (400.0, float(100 + height)), (250.0, float(100 + height)))
    )
    window._capture_back_button.click()
    assert window._back_pattern is not None
    window._auto_mode.setCurrentIndex(2)
    with (
        patch("wuwatcg_assistant.ui.time.monotonic", return_value=10) as clock,
        patch.object(window, "_display_recognition", wraps=window._display_recognition) as display,
    ):
        window._on_frame(face_down)
        clock.return_value = 10.3
        window._on_frame(face_down)
        assert window._auto_job is None
        display.assert_not_called()
        clock.return_value = 11
        window._on_frame(face_up)
        clock.return_value = 11.3
        window._on_frame(face_up)
        qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._auto_previous.card.code == card.code
        display.assert_not_called()
        clock.return_value = 11.6
        window._on_frame(face_up)
        qtbot.waitUntil(lambda: window._auto_status_key == "auto_confirmed", timeout=10_000)
        display.assert_called_once()
    assert window._candidates[0].card.code == card.code
    window.close()
