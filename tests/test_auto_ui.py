import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from wuwatcg_assistant.catalog import Card, CardCatalog
from wuwatcg_assistant.i18n import Language
from wuwatcg_assistant.recognition import RecognitionCandidate, RecognitionResult
from wuwatcg_assistant.ui import MainWindow

POLYGON = ((80.0, 60.0), (140.0, 60.0), (140.0, 150.0), (80.0, 150.0))
CANDIDATE = RecognitionCandidate(
    Card("TEST-001", "Test", "character", ()),
    Path("missing.png"),
    30,
    20,
    18,
    0.9,
    True,
    POLYGON,
)
CONFIDENT = RecognitionResult((CANDIDATE,), 10, True)


@pytest.fixture
def calibrated_window(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window._index_ready = True
    window._latest_frame = np.zeros((240, 320, 3), dtype=np.uint8)
    window._manual_frame_size = (320, 240)
    window._on_recognition_completed(window._request_id, CONFIDENT)
    window._calibrate_button.click()
    yield window
    window.close()


def test_calibration_starts_in_difference_only_mode(calibrated_window):
    window = calibrated_window
    assert window._calibration.card_size == (60, 90)
    assert window._auto_mode.currentIndex() == 1
    placed = window._latest_frame.copy()
    placed[60:150, 80:140] = 180
    with patch("wuwatcg_assistant.ui.time.monotonic", side_effect=[1, 1.6, 2, 2.6]):
        window._on_frame(window._latest_frame)
        window._on_frame(window._latest_frame)
        window._on_frame(placed)
        window._on_frame(placed)
    assert window._video._motion_regions
    assert window._auto_job is None
    assert window._auto_status_key == "auto_changed"
    assert window._candidates == CONFIDENT.candidates


def test_auto_requires_separate_confirmations_and_does_not_queue_frames(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window._auto_regions = [POLYGON]
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(time.monotonic())
        first_id = window._request_id
        window._schedule_auto_recognition(time.monotonic() + 1)
        assert start.call_count == 1
        with patch.object(window, "_display_recognition") as display:
            window._on_recognition_completed(first_id, CONFIDENT)
            display.assert_not_called()
            window._schedule_auto_recognition(time.monotonic() + 1)
            assert start.call_count == 2
            window._on_recognition_completed(window._request_id, CONFIDENT)
            display.assert_called_once()
    assert window._auto_status_key == "auto_confirmed"
    assert not window._auto_regions


def test_new_motion_discards_in_flight_result(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window._auto_regions = [POLYGON]
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
    window._motion.revision += 1
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(window._request_id, CONFIDENT)
        display.assert_not_called()
    assert window._auto_job is None


def test_failed_auto_matching_preserves_previous_card(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window._auto_regions = [POLYGON]
    with patch.object(window._thread_pool, "start"):
        for _ in range(3):
            window._schedule_auto_recognition(time.monotonic() + 1)
            window._on_recognition_failed(window._request_id, "test failure")
    assert window._candidates == CONFIDENT.candidates
    assert window._auto_status_key == "auto_uncertain"
    assert not window._auto_regions


def test_manual_selection_pauses_auto_and_rejects_old_results(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window._auto_regions = [POLYGON]
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
        auto_id = window._request_id
        window._recognize_region(POLYGON)
    assert window._auto_mode.currentIndex() == 0
    assert not window._auto_regions
    assert window._auto_job is None
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(auto_id, CONFIDENT)
        display.assert_not_called()


def test_camera_stop_and_resolution_change_invalidate_calibration(calibrated_window):
    window = calibrated_window
    window._on_frame(np.zeros((480, 640, 3), dtype=np.uint8))
    assert window._calibration is None
    assert not window._auto_mode.isEnabled()
    assert window._auto_status_key == "auto_recalibrate"
    window._stop_camera()
    assert window._latest_frame is None
    assert not window._calibrate_button.isEnabled()


def test_language_change_preserves_mode_and_multiple_frames_need_same_card(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window.set_language(Language.EN)
    assert window._auto_mode.currentIndex() == 2
    window._auto_regions = [POLYGON]
    other = replace(CANDIDATE, card=replace(CANDIDATE.card, code="TEST-002"))
    with patch.object(window._thread_pool, "start"):
        for candidate in (CANDIDATE, other, CANDIDATE):
            window._schedule_auto_recognition(time.monotonic() + 1)
            window._on_recognition_completed(
                window._request_id, RecognitionResult((candidate,), 10, True)
            )
    assert window._auto_status_key == "auto_uncertain"
