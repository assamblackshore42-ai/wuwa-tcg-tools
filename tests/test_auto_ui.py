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

POLYGON = ((200.0, 85.0), (260.0, 85.0), (260.0, 175.0), (200.0, 175.0))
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
EMPTY = RecognitionResult((), 10, False)


@pytest.fixture
def calibrated_window(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window._index_ready = True
    frame = np.full((480, 640, 3), 35, np.uint8)
    frame[85:175, 200:260] = np.random.default_rng(3).integers(0, 255, (90, 60, 3), np.uint8)
    window._on_frame(frame)
    window._on_recognition_completed(window._request_id, CONFIDENT)
    window._apply_calibration(CardCalibration.from_polygon(POLYGON, (640, 480)))
    yield window
    window.close()


def complete(window, now, result=CONFIDENT):
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(now)
        assert start.call_count == 1
        window._on_recognition_completed(window._request_id, result)


def test_zone_toggle_resets_pending_work_and_rejects_old_results(calibrated_window):
    window = calibrated_window
    assert frozenset(window._recognition_zone_actions) == AUTO_ZONE_KEYS
    assert {
        key for key, action in window._recognition_zone_actions.items() if action.isChecked()
    } == {"zone_action"}
    window._auto_mode.setCurrentIndex(2)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(0)
    request_id = window._request_id
    tracker = window._tracker
    window._recognition_zone_actions["zone_concerto"].trigger()
    selected = frozenset({"zone_action", "zone_concerto"})
    assert window._enabled_recognition_zones == selected
    assert window._video._recognition_zones == selected
    assert window._tracker is not tracker
    assert window._auto_job is None
    assert window._video._motion_regions == ()
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(request_id, CONFIDENT)
        display.assert_not_called()
    window.set_language(Language.EN)
    assert window._recognition_zones_menu.title() == "Recognition zones"
    assert window._recognition_zone_actions["zone_concerto"].isChecked()
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(1)
    assert start.call_args.args[0]._allowed_regions == automatic_card_regions((640, 480), selected)


def test_all_zones_off_pauses_detection_and_can_be_reenabled(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window._recognition_zone_actions["zone_action"].setChecked(False)
    assert window._auto_status_key == "auto_no_zones"
    with patch.object(window._thread_pool, "start") as start:
        window._on_frame(window._latest_frame)
        start.assert_not_called()
    window._recognition_zone_actions["zone_action"].trigger()
    assert window._auto_status_key == "auto_ready"


def test_zone_selection_before_registration_does_not_cancel_setup(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window._on_frame(np.zeros((480, 640, 3), np.uint8))
    setup, request_id = window._setup, window._request_id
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


def test_calibration_keeps_difference_diagnostics_separate(calibrated_window):
    window = calibrated_window
    assert window._auto_mode.currentIndex() == 1
    placed = window._latest_frame.copy()
    placed[85:175, 200:260] = 180
    with patch("wuwatcg_assistant.ui.time.monotonic", side_effect=[1, 1.6, 2, 2.6]):
        window._on_frame(window._latest_frame)
        window._on_frame(window._latest_frame)
        window._on_frame(placed)
        window._on_frame(placed)
    assert window._auto_job is None
    assert window._candidates == CONFIDENT.candidates


def test_auto_requires_separate_confirmations_and_does_not_queue_frames(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    with patch.object(window._thread_pool, "start") as start:
        window._schedule_auto_recognition(0)
        first_id = window._request_id
        window._schedule_auto_recognition(1)
        assert start.call_count == 1
        with patch.object(window, "_display_recognition") as display:
            window._on_recognition_completed(first_id, CONFIDENT)
            display.assert_not_called()
            window._schedule_auto_recognition(0.1)
            assert start.call_count == 1
            window._schedule_auto_recognition(0.25)
            window._on_recognition_completed(window._request_id, CONFIDENT)
            display.assert_called_once()
    assert window._auto_status_key == "auto_confirmed"


def test_removed_card_rejects_in_flight_result(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    complete(window, 0)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(0.25)
    window._latest_frame = window._latest_frame.copy()
    window._latest_frame[85:175, 200:260] = 35
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(window._request_id, CONFIDENT)
        display.assert_not_called()
    assert window._auto_job is None


def test_failed_matching_preserves_previous_card_and_keeps_retrying(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    for now in range(5):
        complete(window, now, EMPTY)
    assert window._candidates == CONFIDENT.candidates
    assert window._auto_status_key == "auto_uncertain"
    with patch.object(window, "_display_recognition") as display:
        complete(window, 5)
        display.assert_not_called()
        complete(window, 5.25)
        display.assert_called_once()


def test_surrounding_motion_does_not_discard_confirmation(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    with patch.object(window, "_display_recognition") as display:
        complete(window, 0)
        arm = window._latest_frame.copy()
        arm[65:180, 270:305] = (100, 160, 200)
        with (
            patch.object(window._thread_pool, "start"),
            patch("wuwatcg_assistant.ui.time.monotonic", return_value=0.25),
        ):
            window._on_frame(arm)
        window._on_recognition_completed(window._request_id, CONFIDENT)
        display.assert_called_once()
    assert window._auto_status_key == "auto_confirmed"


def test_simultaneous_cards_prompt_once_then_new_placement_wins(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    other = replace(
        CANDIDATE,
        card=replace(CANDIDATE.card, code="TEST-002"),
        polygon=tuple((x + 120, y) for x, y in POLYGON),
    )
    two = RecognitionResult((CANDIDATE, other), 10, True)
    complete(window, 0, two)
    complete(window, 0.25, two)
    assert window._auto_status_key == "auto_multiple"
    assert window._candidate_selector.currentIndex() == -1
    complete(window, 0.5, two)
    assert window._candidate_selector.currentIndex() == -1
    window._candidate_selector.setCurrentIndex(1)
    assert window._auto_status_key == "auto_confirmed"
    third = replace(other, card=replace(other.card, code="TEST-003"))
    complete(window, 0.75, RecognitionResult((CANDIDATE, third), 10, True))
    complete(window, 1, RecognitionResult((CANDIDATE, third), 10, True))
    assert window._candidates == (third,)


def test_manual_selection_pauses_auto_and_rejects_old_results(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(0)
        auto_id = window._request_id
        window._recognize_region(POLYGON)
    assert window._auto_mode.currentIndex() == 0
    assert window._auto_job is None
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(auto_id, CONFIDENT)
        display.assert_not_called()


def test_resolution_change_invalidates_pending_recognition(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    with patch.object(window._thread_pool, "start"):
        window._schedule_auto_recognition(0)
        old_id = window._request_id
        window._on_frame(np.zeros((600, 800, 3), np.uint8))
    assert window._calibration is None
    assert not window._auto_mode.isEnabled()
    with patch.object(window, "_display_recognition") as display:
        window._on_recognition_completed(old_id, CONFIDENT)
        display.assert_not_called()


def test_language_change_keeps_mode_and_inconsistent_ids_never_confirm(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    window.set_language(Language.EN)
    other = replace(CANDIDATE, card=replace(CANDIDATE.card, code="TEST-002"))
    with patch.object(window, "_display_recognition") as display:
        for now, candidate in enumerate((CANDIDATE, other, CANDIDATE)):
            complete(window, now * 0.25, RecognitionResult((candidate,), 10, True))
        display.assert_not_called()
    assert window._auto_mode.currentIndex() == 2


def test_recognition_status_is_a_compact_accessible_icon(calibrated_window):
    window = calibrated_window
    for key, values in (
        ("auto_checking", {}),
        ("auto_confirmed", {}),
        ("auto_uncertain", {}),
        ("auto_multiple", {"count": 2}),
        ("auto_paused", {}),
        ("auto_recalibrate", {}),
    ):
        window._set_auto_status(key, **values)
        icon = window._auto_status
        assert icon.text() == ""
        assert not icon.pixmap().isNull()
        assert icon.width() == icon.height() == 28
        assert icon.toolTip() == icon.accessibleName()
        assert icon.toolTip()
    window._set_auto_status("auto_multiple", count=2)
    japanese = window._auto_status.toolTip()
    window.set_language(Language.EN)
    assert window._auto_status.toolTip() != japanese
    assert "2" in window._auto_status.toolTip()


def test_automatic_result_reports_status_only_in_the_icon(calibrated_window):
    window = calibrated_window
    window._auto_mode.setCurrentIndex(2)
    previous = window._status.text()
    complete(window, 0)
    complete(window, 0.25)
    assert window._status.text() == previous
    assert window._auto_status_key == "auto_confirmed"
