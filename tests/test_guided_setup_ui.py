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
    card = catalog.by_code("BP01-050")
    front = np.full((480, 640, 3), 35, np.uint8)
    front[180:390, 245:395] = cv2.resize(decode_image(card.variants[0].image_path), (150, 210))
    region = ((245.0, 180.0), (395.0, 180.0), (395.0, 390.0), (245.0, 390.0))
    candidate = RecognitionCandidate(
        card, card.variants[0].image_path, 30, 20, 18, 0.9, False, region
    )
    back = front.copy()
    back[180:390, 245:395] = (150, 70, 45)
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


def test_no_dialogs_or_registration_buttons_and_both_steps_are_required(window, scene):
    front, back, result = scene
    assert not window.findChildren(QDialog)
    assert not window._setup_panel.findChildren(QPushButton)
    assert not window._auto_mode.isEnabled()
    feed(window, front, 0, result)
    assert window._setup.stage == SetupStage.FRONT
    assert window._video._setup_active
    assert window._video.card_zones_visible
    assert window._card_zones_action.isChecked()
    assert "準備" in window._setup_instruction.text()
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
    assert window._setup.stage == SetupStage.READY
    assert not window._video._setup_active
    assert window._video.card_zones_visible
    assert window._calibration.card_size == (150, 210)
    assert window._back_pattern.mode == CardBackMode.SOLID
    assert not window._back_preview.pixmap().isNull()
    assert window._auto_mode.isEnabled()
    assert window._auto_mode.currentIndex() == 2
    assert window._baseline_button.isEnabled()
    assert window._motion.back_pattern is window._back_pattern


def test_clicks_and_drags_do_not_interrupt_mandatory_registration(window, scene):
    front, _, result = scene
    feed(window, front, 0, result)
    with patch.object(window._thread_pool, "start") as start:
        window._recognize_at(300, 200)
        window._recognize_region(((245.0, 180.0), (395.0, 180.0), (395.0, 390.0), (245.0, 390.0)))
        start.assert_not_called()
    assert window._setup.stage == SetupStage.FRONT


@pytest.mark.parametrize("stage", ["front", "back"])
@pytest.mark.parametrize("change", ["stop", "resolution", "error", "reconnect"])
def test_camera_changes_invalidate_inflight_setup_results(window, scene, stage, change):
    front, back, result = scene
    if stage == "back":
        front_step(window, scene)
        frame, recognition = back, EMPTY
    else:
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


def test_worker_failure_does_not_register_empty_result_as_back(window, scene):
    front_step(window, scene)
    _, back, _ = scene
    window._engine.recognize.side_effect = RuntimeError("test failure")
    for now in (2.0, 3.0, 4.0):
        feed(window, back, now, EMPTY)
    assert window._setup.stage == SetupStage.BACK
    assert window._back_pattern is None
    assert window._setup_job is None
    assert not window._auto_mode.isEnabled()


def test_language_change_preserves_registration_progress(window, scene):
    front_step(window, scene)
    window.set_language(Language.EN)
    assert window._setup.stage == SetupStage.BACK
    assert window._setup_title.text() == "2 / 2  Register card back"
    assert "required" in window._back_status.text()
    window.set_language(Language.ZH_CN)
    assert window._setup.stage == SetupStage.BACK
    assert "2 / 2" in window._setup_title.text()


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
        back[180:390, 245:395] = sample
    window = MainWindow(engine.catalog, build_index=False)
    qtbot.addWidget(window)
    window._engine = engine
    window._index_ready = True
    window._on_camera_opened("")
    with patch("wuwatcg_assistant.ui.time.monotonic", return_value=0) as clock:
        for frame, times in ((front, (0.0, 1.0, 1.7, 2.4)), (back, (3.0, 4.0, 4.7, 5.4))):
            for now in times:
                clock.return_value = now
                window._on_frame(frame)
                qtbot.waitUntil(lambda: window._setup_job is None, timeout=10_000)
        assert window._setup.stage == SetupStage.READY
        expected = CardBackMode.PATTERNED if patterned else CardBackMode.SOLID
        assert window._back_pattern.mode == expected
        assert window._auto_mode.currentIndex() == 2
        for now in (6.0, 6.5):
            clock.return_value = now
            window._on_frame(back)
        for now in (7.0, 7.5, 8.0, 8.5):
            clock.return_value = now
            window._on_frame(front)
            qtbot.waitUntil(lambda: window._auto_job is None, timeout=10_000)
        assert window._candidates[0].card.code == card.code
        assert window._auto_status_key == "auto_confirmed"
    window.close()
