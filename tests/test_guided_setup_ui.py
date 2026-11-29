from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QDialog, QPushButton

from wuwatcg_assistant.card_back import CardBackMode
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.guided_setup import SetupStage
from wuwatcg_assistant.i18n import Language
from wuwatcg_assistant.recognition import (
    RecognitionCandidate,
    RecognitionEngine,
    RecognitionResult,
    decode_image,
)
from wuwatcg_assistant.ui import MainWindow

EMPTY = RecognitionResult((), 1, False)


@pytest.fixture
def window(qtbot):
    result = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(result)
    result._engine = Mock()
    yield result
    result.close()


@pytest.fixture
def scene():
    catalog = CardCatalog.load(Path(__file__).resolve().parents[1] / "assets" / "cards")
    card = catalog.by_code("BP01-049")
    front = np.full((480, 640, 3), 35, np.uint8)
    front[180:390, 245:395] = cv2.resize(decode_image(card.variants[0].image_path), (150, 210))
    region = ((245.0, 180.0), (395.0, 180.0), (395.0, 390.0), (245.0, 390.0))
    candidate = RecognitionCandidate(
        card, card.variants[0].image_path, 30, 20, 18, 0.9, False, region
    )
    back = np.full_like(front, 35)
    back[135:345, 245:395] = (150, 70, 45)
    return front, back, RecognitionResult((candidate,), 1, True)


def feed(window, frame, now, result):
    window._engine.recognize.return_value = result
    with (
        patch("wuwatcg_assistant.ui.time.monotonic", return_value=now),
        patch.object(window._thread_pool, "start") as start,
    ):
        window._on_frame(frame)
    if start.called:
        start.call_args.args[0].run()
    return start


def front_step(window, scene):
    front, _, result = scene
    window._index_ready = True
    window._on_camera_opened("")
    for now in (0.0, 1.0, 1.7):
        feed(window, front, now, result)
    assert window._setup.stage == SetupStage.BACK


def test_registration_keeps_the_sample_card_out_of_results(window, scene):
    front_step(window, scene)
    assert window._setup.front is not None
    assert window._candidates == ()
    assert not window._candidate_selector.isEnabled()
    assert window._card_image._source_pixmap.isNull()

    feed(window, scene[1], 2, EMPTY)
    window._confirm_back_button.click()
    assert window._setup.stage == SetupStage.READY
    assert window._image_area.currentWidget() is window._card_image
    assert window._candidates == ()
    assert not window._candidate_selector.isEnabled()
    assert window._card_image._source_pixmap.isNull()
    window.set_language(Language.EN)
    assert window._candidates == ()
    assert window._card_image._source_pixmap.isNull()


def test_step_guide_tracks_completion_language_and_camera_restart(window, scene):
    front, back, result = scene
    window._index_ready = True
    feed(window, front, 0, result)
    steps = window._setup_steps
    assert [badge.text() for badge in steps._badges] == ["1", "2"]
    assert "1 / 2" in steps.accessibleName()
    for now in (1.0, 1.7):
        feed(window, front, now, result)
    assert [badge.text() for badge in steps._badges] == ["✓", "2"]
    assert "2 / 2" in steps.accessibleName()
    window.set_language(Language.EN)
    assert [label.text() for label in steps._labels] == ["Card", "Card back"]
    assert steps.accessibleName() == "Registration step 2 of 2"
    feed(window, back, 2, EMPTY)
    window._confirm_back_button.click()
    assert [badge.text() for badge in steps._badges] == ["✓", "✓"]
    assert steps.accessibleName() == "Registration step 2 of 2"
    window._stop_camera()
    assert [badge.text() for badge in steps._badges] == ["1", "2"]
    assert window._image_area.currentWidget() is window._setup_panel


@pytest.mark.parametrize("language", list(Language))
def test_guide_text_and_confirmation_remain_visible_in_each_language(
    qtbot, window, scene, language
):
    window.set_language(language)
    window.show()
    window.resize(1280, 720)
    front, back, result = scene
    window._index_ready = True
    for now in (0.0, 1.0, 1.7):
        feed(window, front, now, result)
        qtbot.wait(1)
        _assert_guide_fits(window)
    assert window._setup_hint.isHidden()
    feed(window, back, 2, EMPTY)
    with patch.object(window._setup, "capture_back", side_effect=ValueError("test failure")):
        window._confirm_back_button.click()
    qtbot.wait(1)
    assert not window._setup_hint.isHidden()
    _assert_guide_fits(window)
    assert window._confirm_back_button.isEnabled()


def _assert_guide_fits(window):
    for widget in (
        window._setup_steps,
        window._setup_title,
        window._setup_instruction,
        window._setup_hint,
        window._confirm_back_button,
    ):
        if widget.isHidden():
            continue
        assert window._setup_panel.rect().contains(widget.geometry())
        if widget.hasHeightForWidth():
            assert widget.height() >= widget.heightForWidth(widget.width())
    # Technical capture details no longer compete with the main instruction.
    assert window._size_status.isHidden()
    assert window._back_status.isHidden()


def test_front_is_automatic_but_back_requires_confirmation(window, scene):
    front, back, result = scene
    assert not window.findChildren(QDialog)
    assert window._image_area.currentWidget() is window._setup_panel
    assert window._setup_panel.parentWidget() is window._image_area
    assert not window._auto_status.isVisible()
    assert window._confirm_back_button in window._setup_panel.findChildren(QPushButton)
    assert window._confirm_back_button.isHidden()
    assert not window._auto_mode.isEnabled()
    feed(window, front, 0, result)
    assert window._setup.stage == SetupStage.FRONT
    assert window._video._setup_active
    assert window._video.card_zones_visible
    assert window._card_zones_action.isChecked()
    assert "準備" in window._setup_hint.text()
    assert not feed(window, front, 1, result).called
    window._index_ready = True
    for now in (2.0, 2.7):
        feed(window, front, now, result)
    assert window._setup.stage == SetupStage.BACK
    assert window._calibration is None
    assert window._back_pattern is None
    assert not window._auto_mode.isEnabled()
    assert not window._baseline_button.isEnabled()
    for now in (3.0, 4.0, 4.7):
        feed(window, back, now, EMPTY)
    assert window._setup.stage == SetupStage.BACK
    assert window._setup_job is None
    assert window._video._analysis_region == window._setup.back_capture_region
    assert window._back_pattern is None
    window._confirm_back_button.click()
    assert window._setup.stage == SetupStage.READY
    assert window._image_area.currentWidget() is window._card_image
    assert window._confirm_back_button.isHidden()
    assert not window._video._setup_active
    assert window._video.card_zones_visible
    assert window._calibration.card_size == (150, 210)
    assert window._back_pattern.mode == CardBackMode.SOLID
    assert np.array_equal(window._back_pattern.image, back[135:345, 245:395])
    assert not window._back_preview.pixmap().isNull()
    assert window._auto_mode.isEnabled()
    assert window._auto_mode.currentIndex() == 2
    assert window._baseline_button.isEnabled()
    assert window._motion.back_pattern is window._back_pattern


def test_capture_failure_keeps_frame_and_confirmation_available_for_retry(window, scene):
    front_step(window, scene)
    _, back, _ = scene
    feed(window, back, 2, EMPTY)
    setup = window._setup
    region = setup.back_capture_region
    with patch.object(setup, "capture_back", side_effect=ValueError("test failure")):
        window._confirm_back_button.click()
    assert window._setup.stage == SetupStage.BACK
    assert window._back_pattern is None
    assert window._confirm_back_button.isEnabled()
    assert "取得できません" in window._setup_hint.text()
    assert window._video._analysis_region == region
    window._confirm_back_button.click()
    assert window._setup.stage == SetupStage.READY
    pattern = window._back_pattern
    window._confirm_back_button.click()
    assert window._back_pattern is pattern


@pytest.mark.parametrize("change", ["stop", "error", "resolution", "reconnect"])
def test_camera_changes_disable_pending_back_confirmation(window, scene, change):
    front_step(window, scene)
    feed(window, scene[1], 2, EMPTY)
    assert window._confirm_back_button.isEnabled()
    if change == "stop":
        window._stop_camera()
    elif change == "error":
        window._on_camera_error("Disconnected")
    elif change == "reconnect":
        window._on_camera_opened("")
    else:
        feed(window, np.zeros((720, 1280, 3), np.uint8), 3, EMPTY)
    assert window._confirm_back_button.isHidden()
    assert not window._confirm_back_button.isEnabled()
    window._confirm_setup_back()
    assert window._back_pattern is None
    assert window._calibration is None
    assert not window._auto_mode.isEnabled()


def test_clicks_and_drags_do_not_interrupt_mandatory_registration(window, scene):
    front, _, result = scene
    feed(window, front, 0, result)
    with patch.object(window._thread_pool, "start") as start:
        window._recognize_at(300, 200)
        window._recognize_region(((245.0, 180.0), (395.0, 180.0), (395.0, 390.0), (245.0, 390.0)))
        start.assert_not_called()
    assert window._setup.stage == SetupStage.FRONT


@pytest.mark.parametrize("change", ["stop", "resolution", "error", "reconnect"])
def test_camera_changes_invalidate_inflight_setup_results(window, scene, change):
    front, back, result = scene
    window._index_ready = True
    frame, recognition = front, result
    feed(window, frame, 3, recognition)
    with (
        patch("wuwatcg_assistant.ui.time.monotonic", return_value=4),
        patch.object(window._thread_pool, "start") as start,
    ):
        window._on_frame(frame)
    task = start.call_args.args[0]
    if change == "stop":
        window._stop_camera()
    elif change == "error":
        window._on_camera_error("Disconnected")
    elif change == "reconnect":
        window._on_camera_opened("")
    else:
        with patch("wuwatcg_assistant.ui.time.monotonic", return_value=5):
            window._on_frame(np.zeros((720, 1280, 3), np.uint8))
    task.run()
    assert window._calibration is None
    assert window._back_pattern is None
    assert not window._auto_mode.isEnabled()
    assert window._setup is None or window._setup.stage == SetupStage.FRONT


def test_back_capture_does_not_schedule_automatic_recognition(window, scene):
    front_step(window, scene)
    _, back, _ = scene
    window._engine.reset_mock()
    window._engine.recognize.side_effect = RuntimeError("must not be called")
    for now in (2.0, 3.0, 4.0):
        feed(window, back, now, EMPTY)
    assert window._setup.stage == SetupStage.BACK
    assert window._back_pattern is None
    assert window._setup_job is None
    window._engine.recognize.assert_not_called()
    assert not window._auto_mode.isEnabled()


def test_language_change_preserves_registration_progress(window, scene):
    front_step(window, scene)
    window.set_language(Language.EN)
    assert window._setup.stage == SetupStage.BACK
    assert window._setup_title.text() == "Align the card back"
    assert "required" in window._back_status.text()
    window.set_language(Language.ZH_CN)
    assert window._setup.stage == SetupStage.BACK
    assert "2 / 2" in window._setup_steps.accessibleName()


@pytest.mark.parametrize("patterned", [False, True])
def test_real_workers_complete_setup_and_detect_a_flip(qtbot, scene, patterned):
    front, back, result = scene
    card = result.primary.card
    engine = RecognitionEngine(CardCatalog((card,)))
    engine.build_index()
    if patterned:
        sample = np.random.default_rng(10).integers(40, 230, (210, 150, 3), np.uint8)
        sample = cv2.GaussianBlur(sample, (5, 5), 0)
        cv2.putText(sample, "BACK", (20, 110), cv2.FONT_HERSHEY_SIMPLEX, 1, (10, 10, 10), 3)
        cv2.rectangle(sample, (0, 0), (149, 209), (240, 240, 240), 3)
        back[135:345, 245:395] = sample
    window = MainWindow(engine.catalog, build_index=False)
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    for action in window._recognition_zone_actions.values():
        action.setChecked(True)
    window._on_camera_opened("")
    with patch("wuwatcg_assistant.ui.time.monotonic", return_value=0) as clock:
        for frame, times in ((front, (0.0, 1.0, 1.7, 2.4)), (back, (3.0, 4.0, 4.7, 5.4))):
            for now in times:
                clock.return_value = now
                window._on_frame(frame)
                qtbot.waitUntil(lambda: window._setup_job is None, timeout=10_000)
        assert window._setup.stage == SetupStage.BACK
        window._confirm_back_button.click()
        assert window._setup.stage == SetupStage.READY
        expected = CardBackMode.PATTERNED if patterned else CardBackMode.SOLID
        assert window._back_pattern.mode == expected
        assert window._auto_mode.currentIndex() == 2
        for now in (6.0, 6.5):
            clock.return_value = now
            window._on_frame(back)
            qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        flipped = np.full_like(front, 35)
        flipped[135:345, 245:395] = front[180:390, 245:395]
        for now in (7.0, 7.5, 8.0, 8.5):
            clock.return_value = now
            window._on_frame(flipped)
            qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._candidates[0].card.code == card.code
        assert window._auto_status_key == "auto_confirmed"
    window.close()
