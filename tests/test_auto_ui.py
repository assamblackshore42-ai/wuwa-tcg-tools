import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest

from wuwatcg_assistant.automatic import CardCalibration
from wuwatcg_assistant.card_zones import AUTO_ZONE_KEYS, automatic_card_regions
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
    window._apply_calibration(CardCalibration.from_polygon(POLYGON, (640, 480)))
    yield window
    window.close()


def prepare_automatic(window):
    window._auto_mode.setCurrentIndex(2)
    window._motion.update(window._latest_frame, 0)
    window._motion.update(window._latest_frame, 0.3)
    window._auto_regions = [POLYGON]
    window._auto_region_revisions[POLYGON] = window._motion.region_revision(POLYGON)


def test_zone_toggle_resets_pending_work_and_rejects_old_results(calibrated_window):
    window = calibrated_window
    assert frozenset(window._recognition_zone_actions) == AUTO_ZONE_KEYS
    assert {
        key for key, action in window._recognition_zone_actions.items() if action.isChecked()
    } == {"zone_action"}
    prepare_automatic(window)
    previous_detector = window._motion
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(time.monotonic())
    request_id = window._request_id
    window._recognition_zone_actions["zone_concerto"].trigger()
    selected = frozenset({"zone_action", "zone_concerto"})
    assert window._enabled_recognition_zones == selected
    assert window._video._recognition_zones == selected
    assert window._motion is not previous_detector
    assert window._motion.allowed_regions == automatic_card_regions((640, 480), selected)
    assert not window._auto_regions
    assert window._auto_job is None
    assert window._video._motion_regions == ()
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(request_id, CONFIDENT)
        display.assert_not_called()
    window.set_language(Language.EN)
    assert window._recognition_zones_menu.title() == "Recognition zones"
    assert window._recognition_zone_actions["zone_back_left"].text() == "Back Area (Left)"
    assert not window._recognition_zone_actions["zone_back_left"].isChecked()
    prepare_automatic(window)
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(time.monotonic())
    assert start.call_args.args[0]._allowed_regions == window._motion.allowed_regions


def test_all_zones_off_pauses_detection_and_can_be_reenabled(calibrated_window):
    window = calibrated_window
    for action in window._recognition_zone_actions.values():
        action.setChecked(False)
    assert window._motion.allowed_regions == ()
    assert window._auto_status_key == "auto_no_zones"
    with patch.object(window._motion, "update") as update:
        window._on_frame(window._latest_frame)
        update.assert_not_called()
    window._recognition_zone_actions["zone_action"].trigger()
    assert window._auto_status_key == "auto_ready"
    assert window._motion.allowed_regions == automatic_card_regions(
        (640, 480), frozenset({"zone_action"})
    )


def test_zone_selection_before_registration_does_not_cancel_setup(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window._on_frame(np.zeros((480, 640, 3), dtype=np.uint8))
    setup = window._setup
    request_id = window._request_id
    window._recognition_zone_actions["zone_concerto"].trigger()
    assert window._setup is setup
    assert window._request_id == request_id
    window._apply_calibration(CardCalibration.from_polygon(POLYGON, (640, 480)))
    assert window._motion.allowed_regions == automatic_card_regions(
        (640, 480), frozenset({"zone_action", "zone_concerto"})
    )
    window._invalidate_calibration()
    assert window._recognition_zone_actions["zone_concerto"].isChecked()
    window.close()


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
    window._recognition_zone_actions["zone_concerto"].setChecked(True)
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
    window._recognition_zone_actions["zone_concerto"].setChecked(True)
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
    assert window._auto_status_key == "guided_required"
    window._stop_camera()
    assert window._latest_frame is None
    assert not window._auto_mode.isEnabled()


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
