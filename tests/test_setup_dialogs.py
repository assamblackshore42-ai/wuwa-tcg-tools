import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from wuwatcg_assistant.card_back import CardBackMode
from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.i18n import Language
from wuwatcg_assistant.ui import CardBackDialog, CardSizeDialog, MainWindow

CARD = ((80.0, 60.0), (140.0, 60.0), (140.0, 150.0), (80.0, 150.0))


@pytest.fixture
def window(qtbot):
    result = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(result)
    result.show()
    yield result
    result.close()


def start_frame(window):
    frame = np.full((480, 640, 3), 35, np.uint8)
    frame[60:150, 80:140] = (150, 70, 45)
    window._on_frame(frame)


def set_size(window):
    start_frame(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    dialog._video.source_region_selected.emit(CARD)
    dialog._confirm.click()


def register_solid(window):
    set_size(window)
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._mode.setCurrentIndex(1)
    dialog._video.set_capture_center((110, 105))
    dialog._confirm.click()


def test_startup_setup_is_below_video_and_follows_camera_and_size_prerequisites(window):
    assert window._setup_dialog is None
    assert not window._calibrate_button.isEnabled()
    assert not window._back_button.isEnabled()
    assert not window._auto_mode.isEnabled()
    assert window._setup_panel.isAncestorOf(window._calibrate_button)
    assert window._setup_panel.isAncestorOf(window._back_button)
    assert window._setup_panel.geometry().top() >= window._video.geometry().bottom()
    start_frame(window)
    assert window._calibrate_button.isEnabled()
    assert not window._back_button.isEnabled()
    set_size(window)
    assert window._back_button.isEnabled()
    assert window._auto_mode.isEnabled()


def test_size_dialog_accepts_a_drag_without_recognizing_a_card(window, qtbot):
    start_frame(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    assert isinstance(dialog, CardSizeDialog)
    assert dialog.isModal()
    assert not dialog._confirm.isEnabled()
    qtbot.waitExposed(dialog)
    video = dialog._video
    target = video._target_rect()
    first = video._source_to_widget(QPointF(80, 60).toTuple(), target).toPoint()
    last = video._source_to_widget(QPointF(140, 150).toTuple(), target).toPoint()
    QTest.mousePress(video, Qt.MouseButton.LeftButton, pos=first)
    QTest.mouseMove(video, last)
    QTest.mouseRelease(video, Qt.MouseButton.LeftButton, pos=last)
    assert dialog._confirm.isEnabled()
    assert window._calibration is None  # The drag is a draft until confirmed.
    dialog._confirm.click()
    assert window._setup_dialog is None
    assert window._calibration.card_size == pytest.approx((60, 90), abs=2)
    assert window._auto_mode.currentIndex() == 1
    assert not window._index_ready


@pytest.mark.parametrize(
    "region",
    [
        ((1.0, 1.0), (8.0, 1.0), (8.0, 8.0), (1.0, 8.0)),
        ((-10.0, 10.0), (50.0, 10.0), (50.0, 100.0), (-10.0, 100.0)),
    ],
)
def test_invalid_size_cannot_be_applied(window, region):
    start_frame(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    dialog._video.source_region_selected.emit(region)
    assert dialog.calibration is None
    assert not dialog._confirm.isEnabled()
    assert dialog._status_key == "size_invalid"


@pytest.mark.parametrize("operation", ["size", "back"])
def test_cancel_or_escape_preserves_size_back_and_previous_mode(window, operation):
    register_solid(window)
    calibration, pattern = window._calibration, window._back_pattern
    window._auto_mode.setCurrentIndex(2)
    (window._calibrate_button if operation == "size" else window._back_button).click()
    dialog = window._setup_dialog
    assert window._auto_mode.currentIndex() == 0
    if operation == "size":
        dialog._video.source_region_selected.emit(
            ((200.0, 100.0), (300.0, 100.0), (300.0, 250.0), (200.0, 250.0))
        )
    else:
        dialog._mode.setCurrentIndex(0)
        dialog._angle.setValue(45)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert window._setup_dialog is None
    assert window._calibration is calibration
    assert window._back_pattern is pattern
    assert window._auto_mode.currentIndex() == 2


def test_retake_uses_new_image_and_clears_draft_size(window):
    start_frame(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    original = dialog.frame.copy()
    dialog._video.source_region_selected.emit(CARD)
    window._on_frame(np.full_like(original, 90))
    assert np.array_equal(dialog.frame, original)
    dialog._retake.click()
    assert (dialog.frame == 90).all()
    assert dialog.calibration is None
    assert not dialog._confirm.isEnabled()


def test_back_capture_uses_displayed_snapshot_and_retake_can_update_it(window):
    set_size(window)
    window._back_button.click()
    dialog = window._setup_dialog
    assert isinstance(dialog, CardBackDialog)
    assert not dialog._clear.isEnabled()
    window._on_frame(np.zeros((480, 640, 3), np.uint8))
    dialog._mode.setCurrentIndex(1)
    dialog._video.set_capture_center((110, 105))
    dialog._confirm.click()
    assert window._back_pattern.mode == CardBackMode.SOLID
    assert np.median(window._back_pattern.image[:, :, 0]) == 150
    window._back_button.click()
    dialog = window._setup_dialog
    window._on_frame(np.full((480, 640, 3), 200, np.uint8))
    dialog._retake.click()
    dialog._confirm.click()
    assert (window._back_pattern.image == 200).all()


def test_applying_new_size_clears_old_back_registration(window):
    register_solid(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    region = ((200.0, 100.0), (300.0, 100.0), (300.0, 250.0), (200.0, 250.0))
    dialog._video.source_region_selected.emit(region)
    dialog._confirm.click()
    assert window._calibration.card_size == (100, 150)
    assert window._back_pattern is None
    assert window._back_sample_region is None
    assert window._back_preview.pixmap().isNull()
    assert window._auto_mode.currentIndex() == 1


@pytest.mark.parametrize("operation", ["size", "back"])
@pytest.mark.parametrize("change", ["stop", "resolution", "error"])
def test_camera_changes_close_setup_without_applying_drafts(window, operation, change):
    set_size(window)
    (window._calibrate_button if operation == "size" else window._back_button).click()
    dialog = window._setup_dialog
    if operation == "size":
        dialog._video.source_region_selected.emit(CARD)
    if change == "stop":
        window._stop_camera()
    elif change == "error":
        window._on_camera_error("Camera disconnected")
    else:
        window._on_frame(np.zeros((720, 1280, 3), np.uint8))
    assert not dialog.isVisible()
    assert window._setup_dialog is None
    assert window._calibration is None
    assert window._auto_mode.currentIndex() == 0
    assert not window._back_button.isEnabled()


def test_resolution_change_also_closes_first_size_dialog(window):
    start_frame(window)
    window._calibrate_button.click()
    window._setup_dialog._video.source_region_selected.emit(CARD)
    window._on_frame(np.zeros((720, 1280, 3), np.uint8))
    assert window._setup_dialog is None
    assert window._calibration is None
    assert window._calibrate_button.isEnabled()


def test_dialog_language_updates_preserve_draft_selection(window):
    start_frame(window)
    window._calibrate_button.click()
    dialog = window._setup_dialog
    dialog._video.source_region_selected.emit(CARD)
    window.set_language(Language.EN)
    assert dialog.windowTitle() == "Set card size"
    assert dialog._confirm.text() == "Use this size"
    assert dialog.calibration.card_size == (60, 90)
    dialog._confirm.click()
    window._back_button.click()
    dialog = window._setup_dialog
    dialog._mode.setCurrentIndex(1)
    dialog._angle.setValue(27)
    window.set_language(Language.ZH_CN)
    assert dialog._mode.currentData() == CardBackMode.SOLID
    assert dialog._angle.value() == 27
    assert dialog._mode.currentText() == "纯色"
