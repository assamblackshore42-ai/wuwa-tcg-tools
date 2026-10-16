import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest

from wuwatcg_assistant.catalog import Card, CardCatalog
from wuwatcg_assistant.i18n import Language
from wuwatcg_assistant.recognition import RecognitionCandidate, RecognitionResult
from wuwatcg_assistant.ui import MainWindow, _RecognitionTask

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
    window._on_frame(np.zeros((480, 640, 3), dtype=np.uint8))
    window._on_recognition_completed(window._request_id, CONFIDENT)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    dialog._video.source_region_selected.emit(POLYGON)
    dialog._confirm.click()
    yield window
    window.close()


def prepare_automatic(window):
    window._auto_mode.setCurrentIndex(2)
    window._motion.update(window._latest_frame, 0)
    window._motion.update(window._latest_frame, 0.3)
    window._auto_regions = [POLYGON]
    window._auto_region_revisions[POLYGON] = window._motion.region_revision(POLYGON)


def test_worker_tries_partial_positions_and_stops_at_first_confident_result(qtbot):
    second = tuple((x + 10, y + 10) for x, y in POLYGON)
    engine = Mock()
    engine.recognize.side_effect = [RecognitionResult((), 3, False), CONFIDENT]
    task = _RecognitionTask(
        1,
        engine,
        np.zeros((240, 320, 3), np.uint8),
        None,
        POLYGON,
        search_regions=(POLYGON, second, POLYGON),
    )
    completed = Mock()
    task.signals.completed.connect(completed)
    task.run()
    assert engine.recognize.call_count == 2
    assert engine.recognize.call_args_list[1].kwargs["region"] == second
    assert completed.call_args.args[1].is_confident


def test_auto_worker_uses_search_crop_but_keeps_broad_stillness_context(calibrated_window):
    from wuwatcg_assistant.automatic import MotionProposal

    window = calibrated_window
    prepare_automatic(window)
    crop = ((85.0, 65.0), (135.0, 65.0), (135.0, 145.0), (85.0, 145.0))
    window._auto_proposals[POLYGON] = MotionProposal(POLYGON, POLYGON, (crop,))
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(time.monotonic())
    task = start.call_args.args[0]
    assert task._search_regions == (crop,)
    assert window._auto_job[2] == POLYGON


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
    prepare_automatic(window)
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
    prepare_automatic(window)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
    moved = window._latest_frame.copy()
    moved[60:150, 80:140] = 180
    window._motion.update(moved, 1)
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(window._request_id, CONFIDENT)
        display.assert_not_called()
    assert window._auto_job is None


def test_failed_auto_matching_preserves_previous_card(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
    with patch.object(window._thread_pool, "start"):
        for _ in range(3):
            window._schedule_auto_recognition(time.monotonic() + 1)
            window._on_recognition_failed(window._request_id, "test failure")
    assert window._candidates == CONFIDENT.candidates
    assert window._auto_status_key == "auto_uncertain"
    assert not window._auto_regions


def test_distant_motion_does_not_discard_confirmation(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
        arm = window._latest_frame.copy()
        arm[20:210, 245:275] = (100, 160, 200)
        with patch("wuwatcg_assistant.ui.time.monotonic", return_value=1):
            window._on_frame(arm)
        window._on_recognition_completed(window._request_id, CONFIDENT)
        assert window._auto_previous == CANDIDATE
        assert window._auto_regions == [POLYGON]
        window._schedule_auto_recognition(time.monotonic() + 1)
        window._on_recognition_completed(window._request_id, CONFIDENT)
    assert window._auto_status_key == "auto_confirmed"


def test_new_settled_region_does_not_replace_a_pending_card(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
    window._auto_previous = CANDIDATE
    second = window._latest_frame.copy()
    second[60:150, 230:290] = (120, 180, 220)
    with (
        patch.object(window._thread_pool, "start"),
        patch("wuwatcg_assistant.ui.time.monotonic", return_value=1) as clock,
    ):
        window._on_frame(second)
        clock.return_value = 1.3
        window._on_frame(second)
    assert len(window._auto_regions) == 2
    assert window._auto_regions[0] == POLYGON
    assert window._auto_previous == CANDIDATE


def test_motion_invalidates_only_its_own_pending_region(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
    other = ((230.0, 60.0), (290.0, 60.0), (290.0, 150.0), (230.0, 150.0))
    window._auto_regions.append(other)
    window._auto_region_revisions[other] = window._motion.region_revision(other)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
        old_id = window._request_id
        moved = window._latest_frame.copy()
        moved[60:150, 80:140] = 180
        with patch("wuwatcg_assistant.ui.time.monotonic", return_value=1):
            window._on_frame(moved)
        assert window._auto_regions == [other]
        window._on_recognition_completed(old_id, CONFIDENT)
        assert window._auto_previous is None
        window._schedule_auto_recognition(time.monotonic() + 1)
        assert window._auto_job[2] == other


def test_manual_selection_pauses_auto_and_rejects_old_results(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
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
    window._on_frame(np.zeros((600, 800, 3), dtype=np.uint8))
    assert window._calibration is None
    assert not window._auto_mode.isEnabled()
    assert window._auto_status_key == "auto_recalibrate"
    window._stop_camera()
    assert window._latest_frame is None
    assert not window._calibrate_button.isEnabled()


def test_language_change_preserves_mode_and_multiple_frames_need_same_card(calibrated_window):
    window = calibrated_window
    prepare_automatic(window)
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


def register_test_back(window):
    window._latest_frame[60:150, 80:140] = np.random.default_rng(8).integers(
        40, 240, (90, 60, 3), dtype=np.uint8
    )
    window._back_button.click()
    dialog = window._setup_dialog
    assert window._auto_mode.currentIndex() == 0
    assert dialog.isModal()
    dialog._video.set_capture_center((110, 105))
    assert window._back_pattern is None
    dialog._confirm.click()


def test_back_capture_stores_preview_and_preserves_pattern_on_mode_change(calibrated_window):
    window = calibrated_window
    with patch.object(window._thread_pool, "start") as start:
        register_test_back(window)
        start.assert_not_called()
    assert window._back_pattern is not None
    assert not window._back_preview.pixmap().isNull()
    assert window._back_status_key == "back_registered"
    assert window._auto_mode.currentIndex() == 1
    assert window._auto_mode.isEnabled()
    pattern = window._back_pattern
    window._auto_mode.setCurrentIndex(2)
    assert window._motion.back_pattern is pattern
    window.set_language(Language.EN)
    assert window._back_status_key == "back_registered"
    window._motion.update(window._latest_frame, 0)
    assert window._motion._back_regions == [POLYGON]


def test_invalid_back_capture_keeps_previous_pattern_and_can_be_cancelled(calibrated_window):
    window = calibrated_window
    register_test_back(window)
    pattern = window._back_pattern
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._video.set_capture_center((4, 4))
    assert not dialog._confirm.isEnabled()
    dialog._capture()
    assert dialog._status_key == "back_invalid"
    assert window._back_pattern is pattern
    dialog.reject()
    assert window._back_status_key == "back_registered"
    assert window._auto_mode.isEnabled()


def test_back_pattern_can_be_cleared_and_is_reset_on_camera_stop(calibrated_window):
    window = calibrated_window
    register_test_back(window)
    window._back_button.click()
    window._setup_dialog._clear.click()
    assert window._back_pattern is None
    assert window._motion.back_pattern is None
    assert window._calibration is not None
    register_test_back(window)
    window._stop_camera()
    assert window._back_pattern is None
    assert not window._back_button.isEnabled()


def test_back_rotation_control_preserves_size_and_normalizes_the_capture(calibrated_window):
    from wuwatcg_assistant.recognition import polygon_dimensions

    window = calibrated_window
    window._latest_frame[:] = np.random.default_rng(2).integers(
        40, 240, window._latest_frame.shape, dtype=np.uint8
    )
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._video.set_capture_center((110, 105))
    initial = dialog._video.capture_region
    dialog._angle.setValue(27)
    region = dialog._video.capture_region
    assert initial != region
    assert polygon_dimensions(region) == pytest.approx((60, 90))
    dialog._confirm.click()
    assert window._back_sample_region == region
    assert window._back_pattern.image.shape == (90, 60, 3)
    assert window._setup_dialog is None
    assert window._video.capture_region is None


def test_solid_registration_is_explicit_and_keeps_registered_mode_on_cancel(calibrated_window):
    from wuwatcg_assistant.card_back import CardBackMode

    window = calibrated_window
    window._latest_frame[60:150, 80:140] = (150, 70, 45)
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._video.set_capture_center((110, 105))
    assert dialog._mode.currentData() == CardBackMode.PATTERNED
    dialog._confirm.click()
    assert window._back_pattern is None
    dialog._mode.setCurrentIndex(1)
    assert window._back_pattern is None
    window.set_language(Language.EN)
    assert dialog._mode.currentText() == "Solid color"
    assert dialog._mode.currentData() == CardBackMode.SOLID
    dialog._confirm.click()
    pattern = window._back_pattern
    assert pattern.mode == CardBackMode.SOLID
    assert window._back_status_key == "back_registered"
    assert window._motion.back_pattern is pattern
    window._auto_mode.setCurrentIndex(2)
    assert window._motion.back_pattern is pattern
    window._back_button.click()
    dialog = window._setup_dialog
    assert dialog._mode.currentData() == CardBackMode.SOLID
    dialog._mode.setCurrentIndex(0)
    dialog.reject()
    assert window._back_pattern is pattern
    assert window._auto_mode.currentIndex() == 2
    window._back_button.click()
    window._setup_dialog._clear.click()
    assert window._back_pattern is None
    assert window._motion.back_pattern is None


def test_nonuniform_solid_capture_keeps_previous_registration(calibrated_window):
    window = calibrated_window
    register_test_back(window)
    previous = window._back_pattern
    window._latest_frame[75:135, 85:135] = 250
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._video.set_capture_center((110, 105))
    dialog._mode.setCurrentIndex(1)
    dialog._confirm.click()
    assert dialog._status_key == "back_solid_invalid"
    assert window._back_pattern is previous
    window.set_language(Language.ZH_CN)
    assert dialog._message.text()
    window.close()
