"""Qt counterpart of packages/match-ui/src's shared match controls.

Keep the palette, radii and state colors aligned with the React components.
Styles are installed on the match widgets, so they also work outside MainWindow.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QLabel, QWidget

TEXT = "#edf4ff"
NEUTRAL = "#94a3b8"
PLAYER = "#46e8f6"
TURN = "#9c93ff"
USED = "#42b7ab"
OPPONENT = "#e0181b"

MATCH_CONTROLS_STYLE = """
QLabel { color: #edf4ff; background: transparent; border: none; }
QFrame#lifeCounterCard, QFrame#turnStateCard, QFrame#battleStatusCard {
    background: #0f1723; border: 1px solid #263448; border-radius: 20px;
}
QFrame#lifeCounterCard {
    border-color: #317380;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #15303c, stop:0.52 #0f1723);
}
QFrame#turnStateCard {
    background: qradialgradient(cx:1, cy:0, radius:1,
        fx:1, fy:0, stop:0 #1d2339, stop:0.55 #0f1723);
}
QPushButton {
    color: #94a3b8; background: #0a111c;
    border: 1px solid #303d51; border-radius: 10px; padding: 6px 10px;
}
QPushButton:hover { color: #edf4ff; border-color: #65758c; }
QPushButton:focus { border: 2px solid #46e8f6; }
QPushButton:pressed { background: #19283a; }
QPushButton[iconOnly="true"] { padding: 0; }
QPushButton[lifeStep="true"] {
    border-color: #396873; border-radius: 14px; padding: 0;
}
QPushButton[lifeStep="true"]:hover { border-color: #46e8f6; background: #102a35; }
QSpinBox#lifeValue {
    color: #edf4ff; background: transparent; border: none; padding: 0;
    selection-background-color: #317380;
}
QSpinBox#lifeValue:focus { background: #102a35; border-radius: 10px; }
QPushButton[action="true"] {
    background: #0a0f16; border: 1px solid #2c394c; border-radius: 14px; padding: 0;
}
QPushButton[action="true"]:hover { border-color: #9c93ff; background: #151a30; }
QPushButton[action="true"]:checked { border-color: #42b7ab; background: #143c3e; }
QPushButton[action="true"]:checked:hover { background: #1a4a49; }
QPushButton[action="true"]:focus { border: 2px solid #46e8f6; }
QFrame#battleStatusOptions {
    border: 1px solid #263448; border-radius: 14px; background: #0b1119;
}
QPushButton[battleStatus] { background: transparent; border-color: transparent; }
QPushButton[battleStatus]:hover { color: #edf4ff; background: #121d2c; }
QPushButton[battleStatus="player_one_advantage"]:checked {
    color: #46e8f6; border-color: #317380; background: #102a35;
}
QPushButton[battleStatus="even"]:checked {
    color: #94a3b8; border-color: #5c6a7f; background: #1f2835;
}
QPushButton[battleStatus="player_two_advantage"]:checked {
    color: #e0181b; border-color: #7c303b; background: #301720;
}
QPushButton[battleStatus]:focus { border: 2px solid #46e8f6; }
"""


REGISTRATION_GUIDE_STYLE = """
QFrame#recognitionSetup {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #10202d, stop:0.55 #0c1420, stop:1 #0a1019);
    border: 1px solid #2c4054; border-radius: 18px;
}
QLabel#registrationTitle { color: #edf4ff; }
QLabel#registrationInstruction { color: #bac8da; }
QLabel#registrationHint { color: #8de7ef; }
QLabel#registrationHint[error="true"] { color: #ffd166; }
QPushButton#confirmCardBack {
    background: #46e8f6; color: #07111c; border: 1px solid #46e8f6;
    border-radius: 12px; padding: 10px 16px; font-weight: bold;
}
QPushButton#confirmCardBack:hover { background: #7df3fc; }
QPushButton#confirmCardBack:pressed { background: #25c9da; }
QPushButton#confirmCardBack:focus { border: 2px solid #edf4ff; }
QPushButton#confirmCardBack:disabled {
    background: #172333; color: #64748b; border-color: #334155;
}
"""


def apply_match_palette(widget: QWidget) -> None:
    """Give the surrounding native controls the match-ui dark surface colors."""
    palette = widget.palette()
    for role, color in (
        (QPalette.ColorRole.Window, "#070b12"),
        (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, "#0f1723"),
        (QPalette.ColorRole.AlternateBase, "#151e2c"),
        (QPalette.ColorRole.Text, TEXT),
        (QPalette.ColorRole.Button, "#0f1723"),
        (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.Mid, "#303d51"),
        (QPalette.ColorRole.Highlight, PLAYER),
        (QPalette.ColorRole.HighlightedText, "#070b12"),
        (QPalette.ColorRole.ToolTipBase, "#0f1723"),
        (QPalette.ColorRole.ToolTipText, TEXT),
    ):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(NEUTRAL))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(NEUTRAL))
    widget.setPalette(palette)


def section_kicker(text: str, color: str) -> QLabel:
    label = QLabel(text)
    font = QFont("Segoe UI")
    font.setPointSizeF(7.5)
    font.setWeight(QFont.Weight.Bold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.3)
    label.setFont(font)
    label.setStyleSheet(f"color: {QColor(color).name()};")
    return label


def shortcut_hint(key: str) -> QLabel:
    """A small keycap that leaves pointer events to the surrounding control."""
    label = QLabel(key)
    label.setObjectName("shortcutHint")
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setFixedSize(18, 14)
    font = QFont("Segoe UI", 7)
    font.setWeight(QFont.Weight.Medium)
    label.setFont(font)
    label.setStyleSheet(
        "color: #94a3b8; background: #0a111c; border: 1px solid #303d51;border-radius: 3px;"
    )
    return label
