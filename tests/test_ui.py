from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPixmap, QResizeEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QSizePolicy, QSplitter

from wuwatcg_assistant.catalog import Card, CardCatalog
from wuwatcg_assistant.i18n import Language, tr
from wuwatcg_assistant.recognition import (
    RecognitionCandidate,
    RecognitionResult,
    polygon_dimensions,
)
from wuwatcg_assistant.ui import (
    DEFAULT_UI_BASE_FONT_PT,
    UI_FONT_SCALE,
    BattleStatus,
    BattleStatusCard,
    LifeCounter,
    MainWindow,
    ScalableImageLabel,
    TurnStatePanel,
    UiFontRole,
    VideoWidget,
)


def test_video_widget_maps_letterboxed_click_to_source(qtbot: object) -> None:
    import numpy as np

    widget = VideoWidget()
    widget.resize(800, 600)
    widget.set_frame(np.zeros((720, 1280, 3), dtype=np.uint8))

    assert widget.map_to_source(QPointF(400, 300)) == (640.0, 360.0)
    assert widget.map_to_source(QPointF(400, 20)) is None


def test_video_widget_maps_drag_rectangle_to_source(qtbot: object) -> None:
    import numpy as np

    widget = VideoWidget()
    widget.resize(800, 600)
    widget.set_frame(np.zeros((720, 1280, 3), dtype=np.uint8))

    region = widget.rectangle_to_source(QPointF(600, 500), QPointF(200, 200))

    assert region == ((320.0, 200.0), (960.0, 200.0), (960.0, 680.0), (320.0, 680.0))


def test_fixed_capture_drag_only_moves_the_calibrated_rotated_rectangle(qtbot):
    import numpy as np

    widget = VideoWidget()
    qtbot.addWidget(widget)
    widget.resize(800, 600)
    widget.set_frame(np.zeros((720, 1280, 3), dtype=np.uint8))
    widget.set_capture_size((100, 150))
    widget.set_capture_angle(37)
    widget.show()
    clicked = QSignalSpy(widget.source_clicked)
    selected = QSignalSpy(widget.source_region_selected)
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(300, 250))
    QTest.mouseMove(widget, QPoint(500, 350))
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(500, 350))
    assert polygon_dimensions(widget.capture_region) == pytest.approx((100, 150))
    assert np.mean(widget.capture_region, axis=0) == pytest.approx((800, 440))
    assert widget.capture_region_valid
    assert clicked.count() == selected.count() == 0
    widget.set_capture_center((2, 2))
    assert not widget.capture_region_valid
    widget.set_capture_size(None)
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
    assert clicked.count() == 1


def test_video_widget_recognition_outline_color_can_be_changed(qtbot: object) -> None:
    widget = VideoWidget()

    assert widget.recognition_outline_color == QColor("#5ce1e6")

    widget.set_recognition_outline_color(QColor("#ff4d8d"))
    assert widget.recognition_outline_color == QColor("#ff4d8d")


def test_video_widget_emits_region_after_drag(qtbot: object) -> None:
    import numpy as np

    widget = VideoWidget()
    widget.resize(800, 600)
    widget.set_frame(np.zeros((720, 1280, 3), dtype=np.uint8))
    widget.show()
    spy = QSignalSpy(widget.source_region_selected)

    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
    QTest.mouseMove(widget, QPoint(600, 500))
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(600, 500))

    assert spy.count() == 1
    assert spy.at(0)[0] == (
        (320.0, 200.0),
        (960.0, 200.0),
        (960.0, 680.0),
        (320.0, 680.0),
    )


def test_card_image_scales_up_with_available_space(qtbot: object) -> None:
    label = ScalableImageLabel()
    label.resize(300, 330)
    source = QPixmap(600, 900)
    source.fill(QColor("red"))
    label.set_source_pixmap(source)
    first_size = label.pixmap().size()

    label.resize(600, 660)
    label.resizeEvent(QResizeEvent(label.size(), first_size))

    assert label.pixmap().width() > first_size.width()
    assert label.pixmap().height() > first_size.height()


def test_result_pane_is_flexible_and_resizable(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    splitter = window.centralWidget()

    assert isinstance(splitter, QSplitter)
    result_pane = splitter.widget(1)
    assert result_pane.maximumWidth() > 10_000
    assert result_pane.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding
    assert splitter.isCollapsible(1) is False


def test_settings_menu_changes_recognition_outline_color(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)

    assert window._settings_button.text() == ""
    assert not window._settings_button.icon().isNull()
    assert window._settings_button.menu() is window._settings_menu
    assert window._settings_menu.actions()[0] is window._outline_color_action
    assert window._settings_menu.actions()[1] is window._language_menu.menuAction()
    assert "menu-indicator" in window._settings_button.styleSheet()
    assert "image: none" in window._settings_button.styleSheet()

    with patch(
        "wuwatcg_assistant.ui.QColorDialog.getColor",
        return_value=QColor("#ff4d8d"),
    ):
        window._outline_color_action.trigger()

    assert window._video.recognition_outline_color == QColor("#ff4d8d")


def test_language_menu_translates_interface_and_uses_official_rule_terms(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)

    window._language_actions[Language.EN].trigger()
    assert window.windowTitle() == "Wuthering Waves: Versus Card Assistant"
    assert window._life_counter._title.text() == "Your Life"
    assert [label.text() for label in window._turn_state._action_labels] == [
        "Level Up",
        "Switch",
        "Charge",
    ]
    assert window._battle_status._status_group.checkedButton().text() == "Even"

    window._language_actions[Language.ZH_CN].trigger()
    assert window._life_counter._title.text() == "己方生命值"
    assert [label.text() for label in window._turn_state._action_labels] == [
        "升级",
        "切换",
        "充能",
    ]
    assert window._battle_status._status_group.checkedButton().text() == "均势"

    assert tr(Language.JA, "switch") == "切り替え"
    assert tr(Language.JA, "charge") == "チャージ"


def test_life_counter_starts_at_20_and_can_be_adjusted(qtbot: object) -> None:
    counter = LifeCounter()

    assert counter.life == 20

    counter._decrease_button.click()
    assert counter.life == 19

    counter._increase_button.click()
    assert counter.life == 20

    counter.adjust(-5)
    counter._reset_button.click()
    assert counter.life == 20
    assert counter._decrease_button.text() == ""
    assert counter._increase_button.text() == ""
    assert counter._close_button.text() == ""
    assert not counter._decrease_button.icon().isNull()
    assert not counter._increase_button.icon().isNull()
    assert counter._reset_button.text() == "リセット"


def test_life_counter_is_visible_by_default_and_can_be_hidden(qtbot: object) -> None:
    counter = LifeCounter()

    assert counter.counter_visible is True

    counter._close_button.click()
    assert counter.counter_visible is False
    assert counter._show_button.isHidden() is False

    counter._show_button.click()
    assert counter.counter_visible is True


def test_typography_roles_scale_from_one_base_size(qtbot: object) -> None:
    counter = LifeCounter()
    panel = TurnStatePanel()
    battle_status = BattleStatusCard()

    counter.set_base_font_size(10.0)
    panel.set_base_font_size(10.0)
    battle_status.set_base_font_size(10.0)

    assert counter._title.font().pointSizeF() == pytest.approx(12.0, abs=0.01)
    assert counter._reset_button.font().pointSizeF() == pytest.approx(10.0, abs=0.01)
    assert counter._value.font().pointSizeF() == pytest.approx(38.0, abs=0.01)
    assert panel._title.font().pointSizeF() == pytest.approx(12.0, abs=0.01)
    assert all(
        label.font().pointSizeF() == pytest.approx(9.5, abs=0.01) for label in panel._action_labels
    )
    assert battle_status._title.font().pointSizeF() == pytest.approx(12.0, abs=0.01)
    assert UI_FONT_SCALE[UiFontRole.SECTION_TITLE][0] == 1.2


def test_player_state_row_places_battle_status_below_life(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    row_layout = window._player_state_row.layout()

    assert row_layout.itemAt(0).widget() is window._life_counter
    assert row_layout.itemAt(1).widget() is window._battle_status
    window.show()
    QApplication.processEvents()
    assert window._battle_status.y() >= window._life_counter.geometry().bottom() + 8
    assert window._life_counter.height() == window._life_counter.sizeHint().height()
    assert window._battle_status.height() == window._battle_status.sizeHint().height()
    assert window._life_counter._title.font().pointSizeF() == pytest.approx(13.5, abs=0.01)
    assert DEFAULT_UI_BASE_FONT_PT == 11.25
    window.close()


@pytest.mark.parametrize("language", list(Language))
def test_match_layout_adapts_to_window_and_splitter_without_losing_state(qtbot, language):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window.set_language(language)
    window._life_counter.adjust(-5)
    window._battle_status.set_status(BattleStatus.PLAYER_TWO_ADVANTAGE)
    window._turn_state._action_buttons["charge"].click()
    window.show()
    for width, height, pane_width, mode in (
        (1280, 720, 400, "compact"),
        (1920, 1080, 850, "horizontal"),
        (1920, 1080, 400, "compact"),
        (2560, 1440, 600, "vertical"),
        (1280, 720, 400, "compact"),
    ):
        window.resize(width, height)
        window._splitter.setSizes([width - pane_width, pane_width])
        qtbot.waitUntil(lambda expected=mode: window._match_layout_mode == expected)
        qtbot.wait(20)
        available = window._match_pane.height() - 18
        assert window._image_area.height() >= available * 0.45
        # The window manager may cap large windows at the monitor's work area.
        assert window.height() <= height
        assert window._life_counter.life == 15
        assert window._battle_status.status == BattleStatus.PLAYER_TWO_ADVANTAGE
        assert window._turn_state.used_actions == frozenset({"charge"})
        assert window._match_controls_scroll.horizontalScrollBar().maximum() == 0
        if mode != "compact":
            assert window._match_controls_scroll.verticalScrollBar().maximum() == 0
        if mode == "horizontal":
            assert window._battle_status.x() > window._life_counter.geometry().right()
        else:
            assert window._battle_status.y() > window._life_counter.geometry().bottom()
    window.close()


def test_match_layout_has_hysteresis_when_height_crosses_the_boundary(qtbot):
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    qtbot.addWidget(window)
    window.show()
    window.resize(1280, 1500)
    window._splitter.setSizes([880, 400])
    qtbot.waitUntil(lambda: window._match_layout_mode == "vertical")
    for height in range(1490, 900, -10):
        window.resize(1280, height)
        qtbot.wait(5)
        if window._match_layout_mode == "compact":
            break
    assert window._match_layout_mode == "compact"
    window.resize(1280, height + 10)
    qtbot.wait(20)
    assert window._match_layout_mode == "compact"
    window.resize(1280, height + 100)
    qtbot.waitUntil(lambda: window._match_layout_mode == "vertical")
    window.close()


def test_compact_controls_preserve_values_and_restore_height(qtbot):
    counter = LifeCounter()
    battle = BattleStatusCard()
    qtbot.addWidget(counter)
    qtbot.addWidget(battle)
    counter.adjust(-3)
    battle.set_status(BattleStatus.PLAYER_TWO_ADVANTAGE)
    heights = [widget.sizeHint().height() for widget in (counter, battle)]
    for widget, height in zip((counter, battle), heights, strict=True):
        widget.set_compact(True)
        assert widget.sizeHint().height() < height
        widget.set_compact(False)
        assert widget.sizeHint().height() == height
    assert counter.life == 17
    assert battle.status == BattleStatus.PLAYER_TWO_ADVANTAGE


def test_battle_status_contents_are_centered_in_card(qtbot: object) -> None:
    battle_status = BattleStatusCard()
    layout = battle_status._card.layout()

    assert layout.itemAt(0).spacerItem() is not None
    assert layout.itemAt(layout.count() - 1).spacerItem() is not None
    assert layout.count() == 5
    for index in (1, 2):
        assert layout.itemAt(index).alignment() & Qt.AlignmentFlag.AlignCenter


def test_turn_actions_toggle_and_reset_without_button_text(qtbot: object) -> None:
    panel = TurnStatePanel()

    assert panel.used_actions == frozenset()
    assert all(button.text() == "" for button in panel._action_buttons.values())
    assert panel._reset_button.text() == ""
    assert all(not icon.pixmap().isNull() for icon in panel._action_icons.values())

    panel._action_buttons["level_up"].click()
    panel._action_buttons["charge"].click()
    assert panel.used_actions == frozenset({"level_up", "charge"})

    panel._reset_button.click()
    assert panel.used_actions == frozenset()


def test_battle_status_starts_even_and_selects_exactly_one_state(qtbot: object) -> None:
    battle_status = BattleStatusCard()
    assert battle_status.status == BattleStatus.EVEN
    assert battle_status._status_group.checkedButton().text() == "互角"
    assert [button.text() for button in battle_status._status_buttons.values()] == [
        "優勢",
        "互角",
        "劣勢",
    ]

    for status in (
        BattleStatus.PLAYER_ONE_ADVANTAGE,
        BattleStatus.PLAYER_TWO_ADVANTAGE,
        BattleStatus.EVEN,
    ):
        button = battle_status._status_buttons[status]
        button.click()
        assert battle_status.status == status
        assert sum(option.isChecked() for option in battle_status._status_buttons.values()) == 1
        assert button.isChecked()
        # Selecting the current option again must not clear or advance the state.
        button.click()
        assert battle_status.status == status
        assert button.isChecked()


def test_battle_status_survives_turn_reset_and_language_changes(qtbot: object) -> None:
    panel = TurnStatePanel()
    battle_status = BattleStatusCard()
    battle_status._status_buttons[BattleStatus.PLAYER_TWO_ADVANTAGE].click()
    assert battle_status._status_group.checkedButton().text() == "劣勢"

    panel._action_buttons["switch"].click()
    panel._reset_button.click()
    assert panel.used_actions == frozenset()
    assert battle_status.status == BattleStatus.PLAYER_TWO_ADVANTAGE

    battle_status.set_language(Language.EN)
    assert battle_status.status == BattleStatus.PLAYER_TWO_ADVANTAGE
    assert battle_status._status_group.checkedButton().text() == "Behind"
    assert battle_status._status_buttons[BattleStatus.PLAYER_TWO_ADVANTAGE].isChecked()
    assert battle_status._status_buttons[BattleStatus.EVEN].text() == "Even"

    battle_status.set_language(Language.ZH_CN)
    assert battle_status._status_group.checkedButton().text() == "劣势"
    battle_status._status_buttons[BattleStatus.EVEN].click()
    assert battle_status._status_group.checkedButton().text() == "均势"


def test_turn_action_status_follows_toggle_language_change_and_reset(qtbot: object) -> None:
    panel = TurnStatePanel()
    button = panel._action_buttons["level_up"]
    status = panel._action_status["level_up"]

    assert status.text() == "未使用"
    button.click()
    assert status.text() == "使用済み"

    panel.set_language(Language.EN)
    assert panel.used_actions == frozenset({"level_up"})
    assert status.text() == "Used"
    assert button.toolTip() == "Mark Level Up as unused"

    panel.reset_actions()
    assert status.text() == "Unused"
    assert button.toolTip() == "Mark Level Up as used"

    panel.set_language(Language.ZH_CN)
    button.click()
    assert status.text() == "已使用"
    button.click()
    assert status.text() == "未使用"


def test_match_shortcuts_use_single_keys_and_follow_button_behavior(qapp: QApplication) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    window.show()
    window.activateWindow()
    qapp.processEvents()
    try:
        # Focus a child control to exercise window-wide routing of plain letters.
        target = window._life_counter._value
        target.setFocus()
        for key, action in (
            (Qt.Key.Key_A, "level_up"),
            (Qt.Key.Key_S, "switch"),
            (Qt.Key.Key_D, "charge"),
        ):
            QTest.keyClick(target, key)
            assert action in window._turn_state.used_actions
            QTest.keyClick(target, key)
            assert action not in window._turn_state.used_actions

        QTest.keyClick(target, Qt.Key.Key_Right)
        assert window._life_counter.life == 21
        QTest.keyClick(target, Qt.Key.Key_Left)
        assert window._life_counter.life == 20
        window._life_counter._value.setValue(0)
        QTest.keyClick(target, Qt.Key.Key_Left)
        assert window._life_counter.life == 0
        window._life_counter._value.setValue(999)
        QTest.keyClick(target, Qt.Key.Key_Right)
        assert window._life_counter.life == 999

        for key, status in (
            (Qt.Key.Key_Q, BattleStatus.PLAYER_ONE_ADVANTAGE),
            (Qt.Key.Key_W, BattleStatus.EVEN),
            (Qt.Key.Key_E, BattleStatus.PLAYER_TWO_ADVANTAGE),
        ):
            QTest.keyClick(target, key)
            assert window._battle_status.status == status
            assert window._battle_status._status_buttons[status].isChecked()

        QTest.keyClick(target, Qt.Key.Key_A)
        QTest.keyClick(target, Qt.Key.Key_S)
        QTest.keyClick(target, Qt.Key.Key_D)
        QTest.keyClick(target, Qt.Key.Key_R)
        assert window._turn_state.used_actions == frozenset()
        assert window._battle_status.status == BattleStatus.PLAYER_TWO_ADVANTAGE

        # The keycap labels survive translation alongside their associated controls.
        window.set_language(Language.EN)
        assert {label.text() for label in window.findChildren(QLabel, "shortcutHint")} == {
            "A",
            "S",
            "D",
            "←",
            "→",
            "Q",
            "W",
            "E",
            "R",
        }
    finally:
        window.close()


def test_match_shortcuts_ignore_modifiers_repeat_hidden_controls_and_dialogs(
    qapp: QApplication,
) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    window.show()
    window.activateWindow()
    qapp.processEvents()
    try:
        for modifiers in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier):
            QTest.keyClick(window, Qt.Key.Key_A, modifiers)
            assert window._turn_state.used_actions == frozenset()

        repeat = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a", True
        )
        qapp.sendEvent(window, repeat)
        assert window._turn_state.used_actions == frozenset()

        window._life_counter._close_button.click()
        QTest.keyClick(window, Qt.Key.Key_Right)
        assert window._life_counter.life == 20

        dialog = QDialog(window)
        dialog.setModal(True)
        dialog.show()
        dialog.activateWindow()
        qapp.processEvents()
        QTest.keyClick(dialog, Qt.Key.Key_A)
        assert window._turn_state.used_actions == frozenset()
        dialog.close()
    finally:
        window.close()


def test_recognition_candidates_use_compact_selector_without_confidence(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    polygon = ((10.0, 20.0), (110.0, 20.0), (110.0, 170.0), (10.0, 170.0))
    candidate = RecognitionCandidate(
        card=Card(code="TEST-001", name="テスト", card_type="character", variants=()),
        reference_path=Path("missing-test-image.png"),
        score=1.0,
        good_matches=12,
        inliers=10,
        inlier_ratio=0.8,
        contains_click=True,
        polygon=polygon,
    )
    result = RecognitionResult(candidates=(candidate,), elapsed_ms=10.0, is_confident=False)

    window._on_recognition_completed(window._request_id, result)

    assert window._candidate_selector.count() == 1
    assert window._candidate_selector.isEnabled()
    assert window._candidate_selector.itemText(0) == "TEST-001  テスト"
    assert "%" not in window._candidate_selector.itemText(0)


def test_completed_recognition_hides_input_selection_but_keeps_result_outline(
    qtbot: object,
) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    polygon = ((10.0, 20.0), (110.0, 20.0), (110.0, 170.0), (10.0, 170.0))
    candidate = RecognitionCandidate(
        card=Card(code="TEST-001", name="テスト", card_type="character", variants=()),
        reference_path=Path("missing-test-image.png"),
        score=1.0,
        good_matches=12,
        inliers=10,
        inlier_ratio=0.8,
        contains_click=True,
        polygon=polygon,
    )
    window._candidates = (candidate,)
    selection_spy = Mock()
    window._video.set_selection = selection_spy

    window._show_candidate(0)

    selection_spy.assert_called_once_with(None, polygon)


def test_failed_recognition_hides_input_selection(qtbot: object) -> None:
    window = MainWindow(CardCatalog(cards=()), build_index=False)
    selection_spy = Mock()
    window._video.set_selection = selection_spy

    window._on_recognition_failed(window._request_id, "failure")

    selection_spy.assert_called_once_with(None)
