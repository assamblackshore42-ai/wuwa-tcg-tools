import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QSignalSpy, QTest

from wuwatcg_assistant.catalog import CardCatalog
from wuwatcg_assistant.i18n import Language
from wuwatcg_assistant.ui import MainWindow, VideoWidget


@pytest.mark.parametrize("frame_size", [(1500, 820), (1280, 720), (640, 480), (720, 1280)])
def test_zone_overlay_scales_inside_video_and_preserves_source(qtbot, frame_size):
    width, height = frame_size
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    widget = VideoWidget()
    qtbot.addWidget(widget)
    widget.resize(900, 700)
    widget.set_frame(frame)
    target = widget._target_rect()
    scale = min(target.width() / 1500, target.height() / 820)
    left = target.center().x() - 750 * scale
    top = target.center().y() - 410 * scale
    # Top edge of the action area, well away from its label and corner radii.
    point = QPointF(left + 750 * scale, top + 40 * scale).toPoint()
    image = widget.grab().toImage()
    assert image.pixelColor(point * image.devicePixelRatio()).lightness() > 180
    # Every painted pixel must lie in the video, including with letterboxing.
    for x, y in [(0, 0), (899, 0), (0, 699), (899, 699)]:
        if not target.contains(QPointF(x, y)):
            assert image.pixelColor(
                round(x * image.devicePixelRatio()), round(y * image.devicePixelRatio())
            ) == QColor("#11151c")
    widget.set_card_zones_visible(False)
    assert widget.grab().toImage().pixelColor(point * image.devicePixelRatio()) == QColor("black")
    assert widget._pixmap.toImage().pixelColor(width // 2, 40) == QColor("black")
    assert not frame.any()


def test_zone_menu_toggle_survives_language_change_and_does_not_intercept_clicks(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    action = window._card_zones_action
    assert action.isChecked()
    assert action.text() == "カードゾーンを表示"
    action.trigger()
    assert not window._video.card_zones_visible
    window.set_language(Language.EN)
    assert action.text() == "Show card zones"
    assert not action.isChecked()
    action.trigger()
    widget = window._video
    widget.set_frame(np.zeros((820, 1500, 3), dtype=np.uint8))
    clicked = QSignalSpy(widget.source_clicked)
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=widget.rect().center())
    assert clicked.count() == 1
    window.close()


def test_ctrl_h_toggles_zones_from_child_control_and_stays_in_sync_with_menu(qtbot, qapp):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    target = window._life_counter._value
    target.setFocus()
    qapp.processEvents()
    action = window._card_zones_action
    QTest.keyClick(target, Qt.Key.Key_H)
    assert window._video.card_zones_visible
    QTest.keyClick(target, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    assert not window._video.card_zones_visible
    assert not action.isChecked()
    window.set_language(Language.EN)
    QTest.keyClick(target, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    assert window._video.card_zones_visible
    assert action.isChecked()
    action.trigger()
    assert not window._video.card_zones_visible
    QTest.keyClick(target, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    assert window._video.card_zones_visible
    assert window._life_counter.life == 20
    window.close()
