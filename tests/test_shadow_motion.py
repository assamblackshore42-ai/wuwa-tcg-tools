from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration, MotionDetector
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.recognition import RecognitionEngine, decode_image
from wuwatcg_assistant.ui import MainWindow

CARD = ((80.0, 60.0), (140.0, 60.0), (140.0, 150.0), (80.0, 150.0))


def scene():
    empty = np.full((240, 320, 3), (150, 170, 180), dtype=np.uint8)
    placed = empty.copy()
    placed[60:150, 80:140] = np.random.default_rng(19).integers(
        30, 230, (90, 60, 3), dtype=np.uint8
    )
    cv2.rectangle(placed, (80, 60), (139, 149), (30, 45, 70), 3)
    return empty, placed


def shade(frame, strength, x=110, y=110):
    yy, xx = np.mgrid[: frame.shape[0], : frame.shape[1]]
    falloff = np.exp(-((xx - x) ** 2 / 70**2 + (yy - y) ** 2 / 95**2))
    return np.clip(frame * (1 - strength * falloff[:, :, None]), 0, 255).astype(np.uint8)


def test_card_is_emitted_while_nearby_shadow_keeps_darkening_and_brightening():
    empty, placed = scene()
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(empty, 0)
    detector.update(empty, 0.3)
    detector.update(placed, 1)
    version = detector.region_revision(CARD)
    events = []
    for now, strength, x in (
        (1.06, 0.5, 90),
        (1.12, 0.1, 120),
        (1.19, 0.55, 130),
        (1.26, 0.15, 100),
    ):
        event = detector.update(shade(placed, strength, x), now)
        events.extend(event.regions)
        assert detector.region_revision(CARD) == version
    assert len(events) == 1
    assert detector.is_region_still(events[0])


@pytest.mark.parametrize("strength", [0.55, -0.35])
def test_lighting_changes_preserve_region_revision_and_do_not_create_a_card(strength):
    _, placed = scene()
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(placed, 0)
    detector.update(placed, 0.3)
    event = detector.update(shade(placed, strength), 1)
    assert detector.region_revision(CARD) == 0
    assert detector.is_region_still(CARD)
    assert event.regions == ()


def test_real_card_motion_under_a_shadow_restarts_stillness():
    empty, placed = scene()
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(shade(placed, 0.45), 0)
    detector.update(shade(placed, 0.45), 0.3)
    moved = empty.copy()
    moved[65:155, 85:145] = placed[60:150, 80:140]
    detector.update(shade(moved, 0.25), 1)
    assert detector.region_revision(CARD) > 0
    assert not detector.is_region_still(CARD)


def test_broad_lighting_change_does_not_clear_calibration():
    _, placed = scene()
    detector = MotionDetector(CardCalibration.from_polygon(CARD, (320, 240)))
    detector.update(placed, 0)
    detector.update(placed, 0.3)
    darker = (placed * 0.6).astype(np.uint8)
    event = detector.update(darker, 1)
    assert event.state != "recalibrate"
    assert detector.region_revision(CARD) == 0


@pytest.mark.parametrize("background", [35, 120, 180])
def test_real_card_is_confirmed_while_shadows_move_across_it(qtbot, background):
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    first = catalog.by_code("BP01-050")
    second = catalog.by_code("BP01-049")
    engine = RecognitionEngine(CardCatalog((first, second)))
    engine.build_index()
    image = decode_image(first.variants[0].image_path)
    height = round(image.shape[0] * 150 / image.shape[1])
    before = np.full((480, 800, 3), background, dtype=np.uint8)
    before[100 : 100 + height, 40:190] = cv2.resize(image, (150, height))
    after = before.copy()
    after[200 : 200 + height, 500:650] = cv2.resize(
        decode_image(second.variants[0].image_path), (150, height)
    )
    manual = engine.recognize(before, (115.0, 150.0))
    assert manual.is_confident
    window = MainWindow(engine.catalog, build_index=False)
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
        clock.return_value = 11
        window._on_frame(after)
        for now, strength, x in (
            (11.06, 0.5, 550),
            (11.12, 0.1, 580),
            (11.19, 0.55, 600),
            (11.26, 0.15, 560),
        ):
            clock.return_value = now
            window._on_frame(shade(after, strength, x, 300))
        assert window._auto_job is not None
        qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._tracker.pending_regions
        clock.return_value = 11.56
        window._on_frame(shade(after, 0.5, 600, 300))
        qtbot.waitUntil(lambda: window._auto_status_key == "auto_confirmed", timeout=10_000)
    assert window._candidates[0].card.code == second.code
    window.close()
