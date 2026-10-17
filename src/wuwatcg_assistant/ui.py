from __future__ import annotations

import math
import time
from enum import StrEnum
from typing import Any, override

import cv2
from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QIcon,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .automatic import CardCalibration, MotionDetector, MotionProposal
from .camera import CameraController
from .card_back import CardBackPattern, fixed_card_polygon
from .card_zones import (
    AUTO_ZONE_KEYS,
    DEFAULT_AUTO_ZONE_KEYS,
    automatic_card_regions,
    card_zone_rects,
)
from .catalog import CardCatalog
from .guided_setup import GuidedSetup, SetupRequest, SetupStage
from .i18n import Language, tr
from .match_theme import (
    MATCH_CONTROLS_STYLE,
    NEUTRAL,
    PLAYER,
    REGISTRATION_GUIDE_STYLE,
    TURN,
    USED,
    apply_match_palette,
    section_kicker,
    shortcut_hint,
)
from .recognition import (
    Image,
    Point,
    Polygon,
    RecognitionCandidate,
    RecognitionEngine,
    RecognitionResult,
)


class VideoWidget(QWidget):
    source_clicked = Signal(float, float)
    source_region_selected = Signal(object)
    capture_region_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(640, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._pixmap: QPixmap | None = None
        self._source_size: tuple[int, int] | None = None
        self._polygon: tuple[Point, Point, Point, Point] | None = None
        self._analysis_region: Polygon | None = None
        self._motion_regions: tuple[Polygon, ...] = ()
        self._click: Point | None = None
        self._drag_origin: QPointF | None = None
        self._drag_position: QPointF | None = None
        self._recognition_outline_color = QColor("#5ce1e6")
        self._card_zones_visible = True
        self._recognition_zones = DEFAULT_AUTO_ZONE_KEYS
        self._setup_active = False
        self._language = Language.JA
        self._capture_size: tuple[float, float] | None = None
        self._capture_center: Point = (0.0, 0.0)
        self._capture_angle = 0.0

    def set_capture_size(self, size: tuple[float, float] | None) -> None:
        if size is not None:
            if self._polygon is not None:
                self._capture_center = (
                    sum(p[0] for p in self._polygon) / 4,
                    sum(p[1] for p in self._polygon) / 4,
                )
            elif self._source_size is not None:
                self._capture_center = (self._source_size[0] / 2, self._source_size[1] / 2)
            self.set_selection(None)
        self._capture_size = size
        self._drag_origin = None
        self._drag_position = None
        self.capture_region_changed.emit()
        self.update()

    def set_capture_center(self, center: Point) -> None:
        self._capture_center = center
        self.capture_region_changed.emit()
        self.update()

    def set_capture_angle(self, angle: float) -> None:
        self._capture_angle = angle
        self.capture_region_changed.emit()
        self.update()

    @property
    def capture_region(self) -> Polygon | None:
        if self._capture_size is None:
            return None
        return fixed_card_polygon(self._capture_center, self._capture_size, self._capture_angle)

    @property
    def capture_region_valid(self) -> bool:
        region = self.capture_region
        if region is None or self._source_size is None:
            return False
        width, height = self._source_size
        return all(0 <= x <= width and 0 <= y <= height for x, y in region)

    def set_frame(self, frame: Image) -> None:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        height, width, channels = rgb.shape
        image = QImage(rgb.data, width, height, channels * width, QImage.Format.Format_RGB888)
        self._pixmap = QPixmap.fromImage(image.copy())
        self._source_size = width, height
        self.update()

    def set_selection(
        self,
        click: Point | None,
        polygon: Polygon | None = None,
        analysis_region: Polygon | None = None,
    ) -> None:
        self._click = click
        self._polygon = polygon
        self._analysis_region = analysis_region
        self.update()

    def set_motion_regions(self, regions: tuple[Polygon, ...]) -> None:
        self._motion_regions = regions
        self.update()

    @property
    def motion_regions(self) -> tuple[Polygon, ...]:
        return self._motion_regions

    @property
    def recognition_outline_color(self) -> QColor:
        return QColor(self._recognition_outline_color)

    def set_recognition_outline_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._recognition_outline_color = QColor(color)
        self.update()

    @property
    def card_zones_visible(self) -> bool:
        return self._card_zones_visible

    def set_card_zones_visible(self, visible: bool) -> None:
        self._card_zones_visible = visible
        self.update()

    def set_setup_active(self, active: bool) -> None:
        self._setup_active = active
        self.update()

    def set_language(self, language: Language) -> None:
        self._language = language
        self.update()

    def map_to_source(self, position: QPointF) -> Point | None:
        if self._source_size is None:
            return None
        target = self._target_rect()
        if not target.contains(position):
            return None
        source_width, source_height = self._source_size
        x = (position.x() - target.x()) * source_width / target.width()
        y = (position.y() - target.y()) * source_height / target.height()
        return x, y

    def rectangle_to_source(self, start: QPointF, end: QPointF) -> Polygon | None:
        first = self.map_to_source(start)
        second = self.map_to_source(end)
        if first is None or second is None:
            return None
        left, right = sorted((first[0], second[0]))
        top, bottom = sorted((first[1], second[1]))
        return (left, top), (right, top), (right, bottom), (left, bottom)

    @override
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._capture_size is not None and event.button() == Qt.MouseButton.LeftButton:
            point = self.map_to_source(event.position())
            if point is not None:
                self.set_capture_center(point)
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.map_to_source(event.position()) is not None
        ):
            self._drag_origin = event.position()
            self._drag_position = event.position()
            self.update()
        super().mousePressEvent(event)

    @override
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._capture_size is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                point = self.map_to_source(self._clamp_to_video(event.position()))
                if point is not None:
                    self.set_capture_center(point)
            event.accept()
            return
        if self._drag_origin is not None:
            self._drag_position = self._clamp_to_video(event.position())
            self.update()
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._capture_size is not None:
            if event.button() == Qt.MouseButton.LeftButton:
                point = self.map_to_source(self._clamp_to_video(event.position()))
                if point is not None:
                    self.set_capture_center(point)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._drag_origin is not None:
            end = self._clamp_to_video(event.position())
            distance = math.hypot(end.x() - self._drag_origin.x(), end.y() - self._drag_origin.y())
            if distance < 8:
                point = self.map_to_source(self._drag_origin)
                if point is not None:
                    self.source_clicked.emit(*point)
            else:
                region = self.rectangle_to_source(self._drag_origin, end)
                if region is not None:
                    self.source_region_selected.emit(region)
            self._drag_origin = None
            self._drag_position = None
            self.update()
        super().mouseReleaseEvent(event)

    @override
    def paintEvent(self, event: Any) -> None:
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#11151c"))
        if self._pixmap is None:
            painter.setPen(QColor("#aeb8c5"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                tr(self._language, "camera_prompt"),
            )
            return

        target = self._target_rect()
        painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        if self._card_zones_visible and not self._setup_active:
            self._draw_card_zones(painter, target)
        region = self.capture_region
        if region is not None:
            color = QColor("#ffd166" if self.capture_region_valid else "#ff5263")
            self._draw_source_polygon(painter, target, region, QPen(color, 3))
        for region in self._motion_regions:
            self._draw_source_polygon(
                painter, target, region, QPen(QColor("#ff9f43"), 2, Qt.PenStyle.DashLine)
            )
        if self._analysis_region is not None:
            self._draw_source_polygon(
                painter,
                target,
                self._analysis_region,
                QPen(QColor("#ffd166"), 2, Qt.PenStyle.DashLine),
            )
        if self._polygon is not None:
            self._draw_source_polygon(
                painter,
                target,
                self._polygon,
                QPen(self._recognition_outline_color, 3),
            )
        if self._click is not None:
            point = self._source_to_widget(self._click, target)
            painter.setPen(QPen(QColor("white"), 2))
            painter.setBrush(QBrush(QColor("#ff5263")))
            painter.drawEllipse(point, 6, 6)
        if self._drag_origin is not None and self._drag_position is not None:
            painter.setPen(QPen(QColor("#ffd166"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QBrush(QColor(255, 209, 102, 35)))
            painter.drawRect(QRectF(self._drag_origin, self._drag_position).normalized())

    def set_recognition_zones(self, zones: frozenset[str]) -> None:
        self._recognition_zones = zones
        self.update()

    def _draw_card_zones(self, painter: QPainter, target: QRectF) -> None:
        scale = min(target.width() / 1500, target.height() / 820)
        painter.save()
        painter.setClipRect(target)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("white"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        font = QFont(self.font())
        font.setPixelSize(max(9, round(23 * scale)))
        font.setBold(True)
        painter.setFont(font)
        for key, (x, y, width, height) in card_zone_rects(target.width(), target.height()):
            disabled = key in AUTO_ZONE_KEYS and key not in self._recognition_zones
            painter.setPen(
                QPen(QColor("#8793a2"), 2, Qt.PenStyle.DashLine)
                if disabled
                else QPen(QColor("white"), 2)
            )
            rect = QRectF(
                target.left() + x,
                target.top() + y,
                width,
                height,
            )
            painter.drawRoundedRect(rect, 5 * scale, 5 * scale)
            label = rect.adjusted(4, 0, -4, -max(5, 12 * scale))
            painter.drawText(
                label,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                tr(self._language, key),
            )
        painter.restore()

    def _target_rect(self) -> QRectF:
        if self._source_size is None:
            return QRectF()
        source_width, source_height = self._source_size
        scale = min(self.width() / source_width, self.height() / source_height)
        width = source_width * scale
        height = source_height * scale
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def _source_to_widget(self, point: Point, target: QRectF) -> QPointF:
        source_width, source_height = self._source_size or (1, 1)
        return QPointF(
            target.x() + point[0] * target.width() / source_width,
            target.y() + point[1] * target.height() / source_height,
        )

    def _clamp_to_video(self, position: QPointF) -> QPointF:
        target = self._target_rect()
        return QPointF(
            min(max(position.x(), target.left()), target.right()),
            min(max(position.y(), target.top()), target.bottom()),
        )

    def _draw_source_polygon(
        self,
        painter: QPainter,
        target: QRectF,
        polygon: Polygon,
        pen: QPen,
    ) -> None:
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        points = [self._source_to_widget(point, target) for point in polygon]
        for start, end in zip(points, points[1:] + points[:1], strict=True):
            painter.drawLine(start, end)


class ScalableImageLabel(QLabel):
    """Display a source pixmap at the largest size that fits the label."""

    def __init__(self, placeholder: str = "") -> None:
        super().__init__(placeholder)
        self._source_pixmap = QPixmap()

    def set_source_pixmap(self, pixmap: QPixmap) -> None:
        self._source_pixmap = pixmap
        self.setText("")
        self._rescale_pixmap()

    def clear_image(self, placeholder: str = "") -> None:
        self._source_pixmap = QPixmap()
        self.clear()
        self.setText(placeholder)

    @override
    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._rescale_pixmap()

    def _rescale_pixmap(self) -> None:
        if self._source_pixmap.isNull():
            return
        target_size = self.contentsRect().size()
        if target_size.isEmpty():
            return
        self.setPixmap(
            self._source_pixmap.scaled(
                target_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class UiFontRole(StrEnum):
    """Semantic roles for text outside the recognition interface."""

    BODY = "body"
    LABEL = "label"
    EMPHASIS = "emphasis"
    SECTION_TITLE = "section_title"


DEFAULT_UI_BASE_FONT_PT = 11.25
UI_FONT_SCALE = {
    UiFontRole.BODY: (1.0, QFont.Weight.Normal),
    UiFontRole.LABEL: (0.95, QFont.Weight.Medium),
    UiFontRole.EMPHASIS: (1.1, QFont.Weight.Bold),
    UiFontRole.SECTION_TITLE: (1.2, QFont.Weight.Bold),
}


def _apply_ui_font(widget: QWidget, base_size: float, role: UiFontRole) -> None:
    """Apply the centralized UI type scale while retaining the OS font family."""
    multiplier, weight = UI_FONT_SCALE[role]
    font = QFont(widget.font())
    font.setPointSizeF(base_size * multiplier)
    font.setWeight(weight)
    widget.setFont(font)


def _add_button_key_hint(button: QPushButton, key: str) -> None:
    """Place a keycap in the lower corner without changing the button's content."""
    layout = QVBoxLayout(button)
    layout.setContentsMargins(3, 3, 3, 3)
    layout.addStretch()
    layout.addWidget(shortcut_hint(key), 0, Qt.AlignmentFlag.AlignRight)


class LifeCounter(QWidget):
    """A compact counter for the local player's life."""

    INITIAL_LIFE = 20

    def __init__(self) -> None:
        super().__init__()
        self._language = Language.JA

        self.setStyleSheet(MATCH_CONTROLS_STYLE)
        self._card = QFrame()
        self._card.setObjectName("lifeCounterCard")
        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(22, 18, 22, 18)
        card_layout.setSpacing(12)

        header = QHBoxLayout()

        self._title = QLabel()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        self._kicker = section_kicker("LIFE POINT", PLAYER)
        heading.addWidget(self._kicker)
        heading.addWidget(self._title)
        header.addLayout(heading)
        header.addStretch()

        self._close_button = QPushButton()
        self._close_button.setIcon(_lucide_icon("x", QColor(NEUTRAL)))
        self._close_button.setProperty("iconOnly", True)
        self._close_button.setIconSize(QSize(18, 18))
        self._close_button.setFixedSize(28, 28)
        self._close_button.setFlat(True)
        self._close_button.clicked.connect(lambda: self._set_counter_visible(False))
        header.addWidget(self._close_button)

        self._value = QSpinBox()
        self._value.setObjectName("lifeValue")
        self._value.setRange(0, 999)
        self._value.setValue(self.INITIAL_LIFE)
        self._value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._value.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._value.setFont(QFont("Bahnschrift", 38, QFont.Weight.Bold))
        self._value.setMinimumWidth(90)

        self._decrease_button = QPushButton()
        self._decrease_button.setProperty("lifeStep", True)
        self._decrease_button.setIcon(_lucide_icon("minus", QColor(PLAYER)))
        self._decrease_button.setIconSize(QSize(24, 24))
        self._decrease_button.setFixedSize(52, 52)
        self._decrease_button.clicked.connect(lambda: self.adjust(-1))
        _add_button_key_hint(self._decrease_button, "←")

        self._increase_button = QPushButton()
        self._increase_button.setProperty("lifeStep", True)
        self._increase_button.setIcon(_lucide_icon("plus", QColor(PLAYER)))
        self._increase_button.setIconSize(QSize(24, 24))
        self._increase_button.setFixedSize(52, 52)
        self._increase_button.clicked.connect(lambda: self.adjust(1))
        _add_button_key_hint(self._increase_button, "→")

        counter_row = QHBoxLayout()
        counter_row.addWidget(self._decrease_button)
        counter_row.addWidget(self._value, 1)
        counter_row.addWidget(self._increase_button)

        self._reset_button = QPushButton()
        self._reset_button.clicked.connect(self.reset)
        self._card_layout = card_layout
        self._header_layout = header

        card_layout.addLayout(header)
        card_layout.addLayout(counter_row)
        card_layout.addWidget(self._reset_button)

        self._show_button = QPushButton()
        self._show_button.clicked.connect(lambda: self._set_counter_visible(True))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._card)
        layout.addWidget(self._show_button)
        self._set_counter_visible(True)
        self.set_language(Language.JA)
        self.set_base_font_size(DEFAULT_UI_BASE_FONT_PT)

    @property
    def life(self) -> int:
        return self._value.value()

    def set_compact(self, compact: bool) -> None:
        self._kicker.setVisible(not compact)
        self._card_layout.removeWidget(self._reset_button)
        self._header_layout.removeWidget(self._reset_button)
        if compact:
            self._header_layout.insertWidget(2, self._reset_button)
        else:
            self._card_layout.addWidget(self._reset_button)
        margin = 10 if compact else 18
        self._card_layout.setContentsMargins(
            14 if compact else 22, margin, 14 if compact else 22, margin
        )
        self._card_layout.setSpacing(6 if compact else 12)
        self._card.updateGeometry()
        outer_layout = self.layout()
        assert outer_layout is not None
        outer_layout.invalidate()

    @property
    def counter_visible(self) -> bool:
        return not self._card.isHidden()

    def adjust(self, amount: int) -> None:
        self._value.setValue(self._value.value() + amount)

    def reset(self) -> None:
        self._value.setValue(self.INITIAL_LIFE)

    def set_base_font_size(self, base_size: float) -> None:
        _apply_ui_font(self._title, base_size, UiFontRole.SECTION_TITLE)
        _apply_ui_font(self._reset_button, base_size, UiFontRole.BODY)
        _apply_ui_font(self._show_button, base_size, UiFontRole.BODY)

    def set_language(self, language: Language) -> None:
        self._language = language
        self._title.setText(tr(language, "life_title"))
        self._close_button.setToolTip(tr(language, "hide_life"))
        self._close_button.setAccessibleName(tr(language, "hide_life"))
        self._value.setAccessibleName(tr(language, "life_title"))
        self._decrease_button.setToolTip(tr(language, "decrease_life"))
        self._decrease_button.setAccessibleName(tr(language, "decrease_life"))
        self._increase_button.setToolTip(tr(language, "increase_life"))
        self._increase_button.setAccessibleName(tr(language, "increase_life"))
        self._reset_button.setText(tr(language, "reset"))
        self._show_button.setText(tr(language, "show_life"))

    def _set_counter_visible(self, visible: bool) -> None:
        self._card.setVisible(visible)
        self._show_button.setVisible(not visible)


_LUCIDE_ELEMENTS = {
    "minus": '<path d="M5 12h14"/>',
    "plus": '<path d="M12 5v14"/><path d="M5 12h14"/>',
    "arrow-left-right": (
        '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>'
    ),
    "check": '<path d="m20 6-11 11-5-5"/>',
    "chevron-left": '<path d="m15 18-6-6 6-6"/>',
    "chevron-right": '<path d="m9 18 6-6-6-6"/>',
    "music": (
        '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>'
    ),
    "refresh-ccw": (
        '<path d="M21 12a9 9 0 0 0-15-6.7L3 8"/><path d="M3 3v5h5"/>'
        '<path d="M3 12a9 9 0 0 0 15 6.7l3-2.7"/><path d="M21 21v-5h-5"/>'
    ),
    "settings": (
        '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25'
        "a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73"
        "l.15.09a2 2 0 0 1 1 1.74v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73"
        "l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20"
        "a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0"
        "l.15.08a2 2 0 0 0 2.73-.73l.22-.38a2 2 0 0 0-.73-2.73l-.15-.09a2 2 0 0 1-1-1.74"
        "v-.51a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73"
        'l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2Z"/>'
        '<circle cx="12" cy="12" r="3"/>'
    ),
    "sparkles": (
        '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9'
        "a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12"
        'l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>'
        '<path d="M5 3v4"/><path d="M19 17v4"/><path d="M3 5h4"/><path d="M17 19h4"/>'
    ),
    "trending-down": '<path d="m22 17-8.5-8.5-5 5L2 7"/><path d="M16 17h6v-6"/>',
    "trending-up": '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
}


def _lucide_icon(name: str, color: QColor | None = None) -> QIcon:
    """Render a Lucide SVG icon into a Qt icon."""
    color = color or QColor("white")
    elements = _LUCIDE_ELEMENTS[name]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"'
        f' fill="none" stroke="{color.name()}" stroke-width="2"'
        f' stroke-linecap="round" stroke-linejoin="round">{elements}</svg>'
    )
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
    painter.end()
    return QIcon(pixmap)


class TurnStatePanel(QWidget):
    """Manual controls for the three once-per-turn actions."""

    ACTIONS = (
        ("level_up", "level_up", "sparkles"),
        ("switch", "switch", "arrow-left-right"),
        ("charge", "charge", "music"),
    )
    SHORTCUT_KEYS = {"level_up": "A", "switch": "S", "charge": "D"}

    def __init__(self) -> None:
        super().__init__()
        self._language = Language.JA
        self._action_buttons: dict[str, QPushButton] = {}
        self._action_translation_keys: dict[str, str] = {}
        self._action_labels: list[QLabel] = []
        self._action_icons: dict[str, QLabel] = {}
        self._action_status: dict[str, QLabel] = {}

        self.setStyleSheet(MATCH_CONTROLS_STYLE)
        card = QFrame()
        card.setObjectName("turnStateCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 18, 22, 18)
        card_layout.setSpacing(18)

        header = QHBoxLayout()
        self._title = QLabel()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(section_kicker("TURN MANAGEMENT", TURN))
        heading.addWidget(self._title)
        header.addLayout(heading)
        header.addStretch()
        self._reset_button = QPushButton()
        self._reset_button.setObjectName("turnReset")
        self._reset_button.setProperty("iconOnly", True)
        self._reset_button.setIcon(_lucide_icon("refresh-ccw", QColor(NEUTRAL)))
        self._reset_button.setIconSize(QSize(18, 18))
        self._reset_button.setFixedSize(34, 34)
        self._reset_button.clicked.connect(self.reset_actions)
        header.addWidget(shortcut_hint("R"))
        header.addWidget(self._reset_button)
        card_layout.addLayout(header)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        for key, translation_key, icon_name in self.ACTIONS:
            button = QPushButton()
            button.setProperty("action", True)
            button.setCheckable(True)
            button.setMinimumHeight(112)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            column = QVBoxLayout(button)
            column.setContentsMargins(8, 12, 8, 12)
            column.setSpacing(5)
            icon = QLabel()
            icon.setFixedSize(38, 38)
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._action_icons[key] = icon
            button.toggled.connect(
                lambda checked, target=button, icon=icon_name, action_key=key: self._update_action(
                    target, icon, action_key, checked
                )
            )
            self._action_buttons[key] = button
            self._action_translation_keys[key] = translation_key
            label = QLabel()
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._action_labels.append(label)
            status = QLabel()
            status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            status.setFont(QFont(self.font().family(), 8))
            self._action_status[key] = status
            # Let the entire tile, including its labels, respond as one button.
            for child in (icon, label, status):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            column.addWidget(icon, 0, Qt.AlignmentFlag.AlignCenter)
            column.addWidget(label)
            footer = QHBoxLayout()
            footer.setSpacing(4)
            footer.addStretch()
            footer.addWidget(status)
            footer.addWidget(shortcut_hint(self.SHORTCUT_KEYS[key]))
            footer.addStretch()
            column.addLayout(footer)
            actions.addWidget(button, 1)
            self._update_action(button, icon_name, key, False)
        card_layout.addLayout(actions)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(card)
        self.set_language(Language.JA)
        self.set_base_font_size(DEFAULT_UI_BASE_FONT_PT)

    @property
    def used_actions(self) -> frozenset[str]:
        return frozenset(key for key, button in self._action_buttons.items() if button.isChecked())

    def reset_actions(self) -> None:
        for button in self._action_buttons.values():
            button.setChecked(False)

    def set_base_font_size(self, base_size: float) -> None:
        _apply_ui_font(self._title, base_size, UiFontRole.SECTION_TITLE)
        for label in self._action_labels:
            _apply_ui_font(label, base_size, UiFontRole.LABEL)

    def set_language(self, language: Language) -> None:
        self._language = language
        self._title.setText(tr(language, "turn_management"))
        self._reset_button.setToolTip(tr(language, "reset_turn_actions_tip"))
        self._reset_button.setAccessibleName(tr(language, "reset_turn_actions"))
        for (key, translation_key, _icon_name), label in zip(
            self.ACTIONS, self._action_labels, strict=True
        ):
            action_label = tr(language, translation_key)
            label.setText(action_label)
            button = self._action_buttons[key]
            button.setAccessibleName(action_label)
            self._update_action(button, _icon_name, key, button.isChecked())

    def _update_action(
        self, button: QPushButton, icon_name: str, action_key: str, checked: bool
    ) -> None:
        color = USED if checked else TURN
        icon = self._action_icons[action_key]
        icon.setPixmap(
            _lucide_icon("check" if checked else icon_name, QColor(color)).pixmap(22, 22)
        )
        icon.setStyleSheet(
            f"background: {'#1b4848' if checked else '#25253e'}; border-radius: 11px;"
        )
        status = self._action_status[action_key]
        status.setText(tr(self._language, "action_used" if checked else "action_unused"))
        status.setStyleSheet(f"color: {USED if checked else NEUTRAL};")
        label = tr(self._language, self._action_translation_keys[action_key])
        tooltip_key = "mark_unused" if checked else "mark_used"
        button.setToolTip(tr(self._language, tooltip_key, action=label))


class BattleStatus(StrEnum):
    """The same three states as match-ui's ApiBattleStatus contract."""

    PLAYER_ONE_ADVANTAGE = "player_one_advantage"
    EVEN = "even"
    PLAYER_TWO_ADVANTAGE = "player_two_advantage"


class BattleStatusCard(QWidget):
    """Explicit, exclusive battle status selection, initially even."""

    OPTIONS = (
        (BattleStatus.PLAYER_ONE_ADVANTAGE, "p1_advantage", "p1_advantage_short"),
        (BattleStatus.EVEN, "battle_even", "even_short"),
        (BattleStatus.PLAYER_TWO_ADVANTAGE, "p2_advantage", "p2_advantage_short"),
    )
    SHORTCUT_KEYS = {
        BattleStatus.PLAYER_ONE_ADVANTAGE: "Q",
        BattleStatus.EVEN: "W",
        BattleStatus.PLAYER_TWO_ADVANTAGE: "E",
    }

    def __init__(self) -> None:
        super().__init__()
        self._language = Language.JA
        self._status = BattleStatus.EVEN
        self.setStyleSheet(MATCH_CONTROLS_STYLE)
        self._card = QFrame()
        self._card.setObjectName("battleStatusCard")

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(18, 18, 18, 18)
        card_layout.setSpacing(6)
        card_layout.addStretch()
        self._kicker = section_kicker("BATTLE STATUS", NEUTRAL)
        card_layout.addWidget(self._kicker, 0, Qt.AlignmentFlag.AlignCenter)
        self._title = QLabel()
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        card_layout.addWidget(self._title, 0, Qt.AlignmentFlag.AlignCenter)

        options = QFrame()
        options.setObjectName("battleStatusOptions")
        options_layout = QHBoxLayout(options)
        options_layout.setContentsMargins(5, 5, 5, 5)
        options_layout.setSpacing(8)
        self._status_group = QButtonGroup(self)
        self._status_group.setExclusive(True)
        self._status_buttons: dict[BattleStatus, QPushButton] = {}
        for status, _label_key, _short_key in self.OPTIONS:
            button = QPushButton()
            button.setProperty("battleStatus", status.value)
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked, selected=status: self.set_status(selected))
            _add_button_key_hint(button, self.SHORTCUT_KEYS[status])
            self._status_group.addButton(button)
            self._status_buttons[status] = button
            options_layout.addWidget(button, 1)
        card_layout.addWidget(options)
        card_layout.addStretch()
        self._card_layout = card_layout
        self._options = options

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._card)
        self.set_language(Language.JA)
        self.set_base_font_size(DEFAULT_UI_BASE_FONT_PT)

    @property
    def status(self) -> BattleStatus:
        return self._status

    def set_compact(self, compact: bool) -> None:
        self._kicker.setVisible(not compact)
        self._card_layout.setContentsMargins(
            10 if compact else 18, 8 if compact else 18, 10 if compact else 18, 8 if compact else 18
        )
        self._card_layout.setDirection(
            QBoxLayout.Direction.LeftToRight if compact else QBoxLayout.Direction.TopToBottom
        )
        self._card.updateGeometry()
        outer_layout = self.layout()
        assert outer_layout is not None
        outer_layout.invalidate()

    def set_base_font_size(self, base_size: float) -> None:
        _apply_ui_font(self._title, base_size, UiFontRole.SECTION_TITLE)
        for button in self._status_buttons.values():
            _apply_ui_font(button, base_size, UiFontRole.LABEL)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + 24)

    def set_language(self, language: Language) -> None:
        self._language = language
        self._title.setText(tr(language, "battle_status"))
        for status, label_key, short_key in self.OPTIONS:
            button = self._status_buttons[status]
            button.setText(tr(language, short_key))
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + 24)
            button.setAccessibleName(tr(language, label_key))
            button.setToolTip(tr(language, label_key))
        self.set_status(self._status)

    def set_status(self, status: BattleStatus) -> None:
        self._status = status
        self._status_buttons[status].setChecked(True)


class _IndexWorker(QThread):
    progress = Signal(int, int)
    ready = Signal()
    failed = Signal(str)

    def __init__(self, engine: RecognitionEngine) -> None:
        super().__init__()
        self._engine = engine

    def run(self) -> None:
        try:
            self._engine.build_index(self._report_progress)
        except InterruptedError:
            return
        except Exception as error:  # noqa: BLE001
            self.failed.emit(str(error))
            return
        self.ready.emit()

    def _report_progress(self, current: int, total: int) -> None:
        if self.isInterruptionRequested():
            raise InterruptedError
        if current == total or current % 5 == 0:
            self.progress.emit(current, total)


class _RecognitionSignals(QObject):
    completed = Signal(int, object)
    failed = Signal(int, str)


class _RecognitionTask(QRunnable):
    def __init__(
        self,
        request_id: int,
        engine: RecognitionEngine,
        frame: Image,
        click: Point | None,
        region: Polygon | None,
        card_size: tuple[float, float] | None = None,
        change_mask: Image | None = None,
        search_regions: tuple[Polygon, ...] | None = None,
        allowed_regions: tuple[Polygon, ...] | None = None,
    ) -> None:
        super().__init__()
        self.signals = _RecognitionSignals()
        self._request_id = request_id
        self._engine = engine
        self._frame = frame
        self._click = click
        self._region = region
        self._card_size = card_size
        self._change_mask = change_mask
        self._search_regions = search_regions
        self._allowed_regions = allowed_regions

    def run(self) -> None:
        started = time.perf_counter()
        try:
            result = RecognitionResult((), 0, False)
            for region in self._search_regions or (self._region,):
                attempt = self._engine.recognize(
                    self._frame,
                    self._click,
                    region=region,
                    card_size=self._card_size,
                    change_mask=self._change_mask,
                    allowed_regions=self._allowed_regions,
                )
                if attempt.is_confident:
                    result = attempt
                    break
                if attempt.primary is not None and (
                    result.primary is None or attempt.primary.score > result.primary.score
                ):
                    result = attempt
            result = RecognitionResult(
                result.candidates, (time.perf_counter() - started) * 1000, result.is_confident
            )
        except Exception as error:  # noqa: BLE001
            self.signals.failed.emit(self._request_id, str(error))
            return
        self.signals.completed.emit(self._request_id, result)


class RegistrationSteps(QWidget):
    """Keep the active and completed registration steps visible together."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._state: tuple[SetupStage | None, Language] | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._badges: list[QLabel] = []
        self._labels: list[QLabel] = []
        for index in range(2):
            if index:
                line = QFrame()
                line.setFixedHeight(1)
                line.setMinimumWidth(12)
                line.setStyleSheet("background: #334155; border: none;")
                row.addWidget(line, 1)
            badge = QLabel(str(index + 1))
            badge.setFixedSize(32, 32)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            _apply_ui_font(badge, DEFAULT_UI_BASE_FONT_PT, UiFontRole.EMPHASIS)
            label = QLabel()
            _apply_ui_font(label, DEFAULT_UI_BASE_FONT_PT, UiFontRole.LABEL)
            self._badges.append(badge)
            self._labels.append(label)
            row.addWidget(badge)
            row.addWidget(label)

    def set_stage(self, stage: SetupStage | None, language: Language) -> None:
        if self._state == (stage, language):
            return
        self._state = stage, language
        current = {None: -1, SetupStage.FRONT: 0, SetupStage.BACK: 1, SetupStage.READY: 2}[stage]
        names = (tr(language, "guided_step_card"), tr(language, "guided_step_back"))
        for index, (badge, label, name) in enumerate(
            zip(self._badges, self._labels, names, strict=True)
        ):
            completed = index < current
            active = index == current
            color = PLAYER if active or completed else "#64748b"
            badge.setText("✓" if completed else str(index + 1))
            badge.setStyleSheet(
                f"color: {color}; border: 2px solid {color}; border-radius: 16px;"
                f"background: {'#102a35' if active else 'transparent'};"
            )
            label.setText(name)
            label_color = PLAYER if active else NEUTRAL if completed else "#64748b"
            label.setStyleSheet(f"color: {label_color};")
        # Screen readers receive the same sequence and completion information.
        self.setAccessibleName(tr(language, "guided_progress", current=max(1, min(2, current + 1))))


class MainWindow(QMainWindow):
    def __init__(
        self,
        catalog: CardCatalog,
        build_index: bool = True,
    ) -> None:
        super().__init__()
        apply_match_palette(self)
        self._language = Language.JA
        self._status_key = "preparing_images"
        self._status_values: dict[str, Any] = {}
        self._card_placeholder_key = "recognition_result"
        self.resize(1280, 800)

        self._engine = RecognitionEngine(catalog)
        self._camera = CameraController()
        self._index_worker: _IndexWorker | None = None
        self._latest_frame: Image | None = None
        self._last_click: Point | None = None
        self._last_region: Polygon | None = None
        self._candidates: tuple[RecognitionCandidate, ...] = ()
        self._request_id = 0
        self._index_ready = False
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(1)
        self._calibration: CardCalibration | None = None
        self._back_pattern: CardBackPattern | None = None
        self._back_sample_region: Polygon | None = None
        self._back_status_key = "back_unset"
        self._back_capture_error = False
        self._setup: GuidedSetup | None = None
        self._setup_job: tuple[int, GuidedSetup, SetupRequest] | None = None
        self._motion: MotionDetector | None = None
        self._enabled_recognition_zones = DEFAULT_AUTO_ZONE_KEYS
        self._motion_tick = 0.0
        self._auto_job: tuple[int, MotionDetector, Polygon, int] | None = None
        self._auto_regions: list[Polygon] = []
        self._auto_proposals: dict[Polygon, MotionProposal] = {}
        self._motion_outlines: list[MotionProposal] = []
        self._auto_region_revisions: dict[Polygon, int] = {}
        self._auto_change_mask: Image | None = None
        self._auto_attempts = 0
        self._auto_previous: RecognitionCandidate | None = None
        self._auto_found: list[RecognitionCandidate] = []
        self._auto_found_revisions: dict[Polygon, tuple[Polygon, int]] = {}
        self._auto_next_attempt = 0.0
        self._auto_status_key = "guided_required"
        self._auto_status_values: dict[str, Any] = {}

        self._video = VideoWidget()
        self._settings_button = QToolButton()
        self._settings_button.setIcon(_lucide_icon("settings", QColor("#657687")))
        self._settings_button.setIconSize(QSize(22, 22))
        self._settings_button.setFixedSize(32, 32)
        self._settings_button.setStyleSheet(
            "QToolButton::menu-indicator { image: none; width: 0px; }"
        )
        self._settings_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._settings_menu = QMenu(self._settings_button)
        self._outline_color_action = QAction(self._settings_menu)
        self._outline_color_action.triggered.connect(self._choose_recognition_outline_color)
        self._settings_menu.addAction(self._outline_color_action)
        self._language_menu = QMenu(self._settings_menu)
        self._settings_menu.addMenu(self._language_menu)
        self._card_zones_action = QAction(self._settings_menu)
        self._card_zones_action.setCheckable(True)
        self._card_zones_action.setShortcut(QKeySequence("Ctrl+H"))
        self._card_zones_action.setAutoRepeat(False)
        self.addAction(self._card_zones_action)
        self._card_zones_action.setChecked(self._video.card_zones_visible)
        self._card_zones_action.toggled.connect(self._video.set_card_zones_visible)
        self._settings_menu.addAction(self._card_zones_action)
        self._recognition_zones_menu = QMenu(self._settings_menu)
        self._recognition_zone_actions: dict[str, QAction] = {}
        for key, _rect in card_zone_rects(1500, 820):
            if key not in AUTO_ZONE_KEYS:
                continue
            action = QAction(self._recognition_zones_menu)
            action.setCheckable(True)
            action.setChecked(key in DEFAULT_AUTO_ZONE_KEYS)
            action.toggled.connect(self._change_recognition_zones)
            self._recognition_zone_actions[key] = action
            self._recognition_zones_menu.addAction(action)
        self._settings_menu.addMenu(self._recognition_zones_menu)
        self._language_action_group = QActionGroup(self._language_menu)
        self._language_action_group.setExclusive(True)
        self._language_actions: dict[Language, QAction] = {}
        for language, label in (
            (Language.JA, "日本語"),
            (Language.EN, "English"),
            (Language.ZH_CN, "简体中文"),
        ):
            action = QAction(label, self._language_action_group)
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked, selected=language: self.set_language(selected) if checked else None
            )
            self._language_menu.addAction(action)
            self._language_actions[language] = action
        self._settings_button.setMenu(self._settings_menu)
        self._camera_selector = QComboBox()
        self._camera_button = QPushButton()
        self._camera_button.clicked.connect(self._toggle_camera)
        self._status = QLabel()
        self._status.setWordWrap(True)
        self._auto_mode = QComboBox()
        self._auto_mode.setEnabled(False)
        self._auto_mode.currentIndexChanged.connect(self._change_auto_mode)
        self._baseline_button = QPushButton()
        self._baseline_button.setEnabled(False)
        self._baseline_button.clicked.connect(self._reset_auto_baseline)
        self._auto_status = QLabel()
        self._auto_status.setWordWrap(True)
        self._back_preview = QLabel()
        self._back_status = QLabel()
        self._back_status.setWordWrap(True)

        self._card_image = ScalableImageLabel()
        self._card_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._card_image.setMinimumHeight(330)
        self._card_image.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self._card_image.setFrameShape(QFrame.Shape.StyledPanel)
        self._candidate_selector = QComboBox()
        self._candidate_selector.setEnabled(False)
        self._candidate_selector.currentIndexChanged.connect(self._show_candidate)
        self._life_counter = LifeCounter()
        self._battle_status = BattleStatusCard()
        self._turn_state = TurnStatePanel()
        self._match_layout_mode = "compact"
        self._match_layout_timer = QTimer(self)
        self._match_layout_timer.setSingleShot(True)
        self._match_layout_timer.timeout.connect(self._update_match_layout)

        self._build_layout()
        self._camera.frame_ready.connect(self._on_frame)
        self._camera.camera_error.connect(self._on_camera_error)
        self._camera.camera_opened.connect(self._on_camera_opened)
        self._camera.devices_changed.connect(self._refresh_camera_devices)
        self._refresh_camera_devices()
        self._video.source_clicked.connect(self._recognize_at)
        self._video.source_region_selected.connect(self._recognize_region)
        self.set_language(Language.JA)
        self._install_match_shortcuts()

        if build_index:
            self._start_indexing()

    def _install_match_shortcuts(self) -> None:
        self._shortcut_buttons = {
            ord(key): self._turn_state._action_buttons[action]
            for action, key in TurnStatePanel.SHORTCUT_KEYS.items()
        }
        self._shortcut_buttons.update(
            {
                ord(key): self._battle_status._status_buttons[status]
                for status, key in BattleStatusCard.SHORTCUT_KEYS.items()
            }
        )
        self._shortcut_buttons.update(
            {
                int(Qt.Key.Key_Left): self._life_counter._decrease_button,
                int(Qt.Key.Key_Right): self._life_counter._increase_button,
                ord("R"): self._turn_state._reset_button,
            }
        )
        application = QApplication.instance()
        assert application is not None
        application.installEventFilter(self)

    @override
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._match_pane and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.LayoutRequest,
            QEvent.Type.Show,
        ):
            self._match_layout_timer.start(0)
        # Handle the same keys regardless of which match control has focus,
        # including the spin box, whose arrow keys otherwise move its cursor.
        if (
            isinstance(event, QKeyEvent)
            and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and self.isActiveWindow()
            and QApplication.activePopupWidget() is None
            and QApplication.activeModalWidget() is None
            and isinstance(watched, QWidget)
            and (watched is self or self.isAncestorOf(watched))
        ):
            button = self._shortcut_buttons.get(event.key())
            if button is not None and button.isVisible() and button.isEnabled():
                event.accept()
                if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    button.click()
                return True
        return super().eventFilter(watched, event)

    def _build_layout(self) -> None:
        controls = QHBoxLayout()
        controls.addWidget(self._settings_button)
        controls.addSpacing(4)
        self._input_label = QLabel()
        controls.addWidget(self._input_label)
        controls.addWidget(self._camera_selector)
        controls.addWidget(self._camera_button)
        controls.addStretch()

        left_layout = QVBoxLayout()
        left_layout.addLayout(controls)
        controls.addWidget(self._auto_mode)
        controls.addWidget(self._baseline_button)
        left_layout.addWidget(self._video, 1)
        self._setup_panel = QFrame()
        self._setup_panel.setObjectName("recognitionSetup")
        self._setup_panel.setStyleSheet(MATCH_CONTROLS_STYLE + REGISTRATION_GUIDE_STYLE)
        setup = QVBoxLayout(self._setup_panel)
        setup.setContentsMargins(24, 24, 24, 24)
        setup.setSpacing(12)
        self._setup_steps = RegistrationSteps()
        setup.addWidget(self._setup_steps)
        setup.addSpacing(12)
        self._setup_title = QLabel()
        self._setup_title.setObjectName("registrationTitle")
        self._setup_title.setWordWrap(True)
        _apply_ui_font(self._setup_title, 20, UiFontRole.BODY)
        title_font = QFont(self._setup_title.font())
        title_font.setBold(True)
        self._setup_title.setFont(title_font)
        setup.addWidget(self._setup_title)
        self._setup_instruction = QLabel()
        self._setup_instruction.setObjectName("registrationInstruction")
        self._setup_instruction.setWordWrap(True)
        _apply_ui_font(self._setup_instruction, DEFAULT_UI_BASE_FONT_PT, UiFontRole.BODY)
        setup.addWidget(self._setup_instruction)
        self._setup_hint = QLabel()
        self._setup_hint.setObjectName("registrationHint")
        self._setup_hint.setWordWrap(True)
        _apply_ui_font(self._setup_hint, DEFAULT_UI_BASE_FONT_PT, UiFontRole.LABEL)
        setup.addWidget(self._setup_hint)
        # Keep captured data available without competing with the next action.
        self._size_status = QLabel(self._setup_panel)
        self._size_status.setWordWrap(True)
        self._size_status.hide()
        for detail in (self._back_preview, self._back_status):
            detail.setParent(self._setup_panel)
            detail.hide()
        self._confirm_back_button = QPushButton()
        self._confirm_back_button.setObjectName("confirmCardBack")
        self._confirm_back_button.setMinimumHeight(46)
        _apply_ui_font(self._confirm_back_button, DEFAULT_UI_BASE_FONT_PT, UiFontRole.EMPHASIS)
        self._confirm_back_button.clicked.connect(self._confirm_setup_back)
        setup.addStretch()
        setup.addWidget(self._confirm_back_button)
        left_layout.addWidget(self._auto_status)
        left_layout.addWidget(self._status)
        left = QWidget()
        left.setLayout(left_layout)

        right_layout = QVBoxLayout()
        self._match_pane_layout = right_layout
        self._image_area = QStackedWidget()
        self._image_area.addWidget(self._card_image)
        self._image_area.addWidget(self._setup_panel)
        self._image_area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        right_layout.addWidget(self._image_area, 1)
        candidate_layout = QHBoxLayout()
        self._candidate_label = QLabel()
        candidate_layout.addWidget(self._candidate_label)
        candidate_layout.addWidget(self._candidate_selector, 1)
        right_layout.addLayout(candidate_layout)
        player_state_layout = QVBoxLayout()
        self._player_state_layout = player_state_layout
        player_state_layout.setContentsMargins(0, 0, 0, 0)
        player_state_layout.setSpacing(8)
        player_state_layout.addWidget(self._life_counter)
        player_state_layout.addWidget(self._battle_status)
        self._player_state_row = QWidget()
        self._player_state_row.setLayout(player_state_layout)
        self._match_controls = QWidget()
        match_controls_layout = QVBoxLayout(self._match_controls)
        match_controls_layout.setContentsMargins(0, 0, 0, 0)
        match_controls_layout.addWidget(self._player_state_row)
        match_controls_layout.addWidget(self._turn_state)
        self._match_controls_scroll = QScrollArea()
        self._match_controls_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._match_controls_scroll.setWidgetResizable(True)
        self._match_controls_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._match_controls_scroll.setWidget(self._match_controls)
        right_layout.addWidget(self._match_controls_scroll)
        right = QWidget()
        right.setLayout(right_layout)
        right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self._match_pane = right
        self._player_state_row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        # Start small so the initial minimum size does not prevent HD windows.
        self._life_counter.set_compact(True)
        self._battle_status.set_compact(True)

        self._splitter = QSplitter()
        self._splitter.addWidget(left)
        self._splitter.addWidget(right)
        self._splitter.setCollapsible(0, False)
        self._splitter.setCollapsible(1, False)
        self._splitter.setStretchFactor(0, 3)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([900, 380])
        self.setCentralWidget(self._splitter)

    def _measure_match_controls(self) -> None:
        # Measure using the current translation and font, independent of the active mode.
        self._life_counter.set_compact(False)
        self._battle_status.set_compact(False)
        self._normal_life_size = self._life_counter._card.sizeHint()
        self._normal_battle_size = self._battle_status.sizeHint()
        compact = self._match_layout_mode == "compact"
        self._life_counter.set_compact(compact)
        self._battle_status.set_compact(compact)
        self._match_layout_timer.start(0)

    def _update_match_layout(self) -> None:
        layout = self._match_pane_layout
        margins = layout.contentsMargins()
        height = self._match_pane.height() - margins.top() - margins.bottom()
        width = self._match_pane.width() - margins.left() - margins.right()
        overhead = max(
            self._candidate_label.sizeHint().height(), self._candidate_selector.sizeHint().height()
        )
        overhead += self._turn_state.sizeHint().height() + 3 * layout.spacing()
        budget = height * 0.55 - overhead
        life = (
            self._normal_life_size
            if self._life_counter.counter_visible
            else self._life_counter._show_button.sizeHint()
        )
        battle = self._normal_battle_size
        gap = self._player_state_layout.spacing()
        # Require extra room before expanding, but shrink as soon as space runs out.
        vertical_margin = 0 if self._match_layout_mode == "vertical" else 24
        horizontal_margin = 0 if self._match_layout_mode == "horizontal" else 24
        if life.height() + battle.height() + gap + vertical_margin <= budget:
            mode = "vertical"
        elif (
            max(life.height(), battle.height()) + horizontal_margin <= budget
            and life.width() + battle.width() + gap + horizontal_margin <= width
        ):
            mode = "horizontal"
        else:
            mode = "compact"
        if mode != self._match_layout_mode:
            self._match_layout_mode = mode
            self._life_counter.set_compact(mode == "compact")
            self._battle_status.set_compact(mode == "compact")
            self._player_state_layout.setDirection(
                QBoxLayout.Direction.LeftToRight
                if mode == "horizontal"
                else QBoxLayout.Direction.TopToBottom
            )
        # Very short windows scroll the controls instead of squeezing the card image away.
        candidate_height = max(
            self._candidate_label.sizeHint().height(), self._candidate_selector.sizeHint().height()
        )
        controls_budget = max(0, int(height * 0.55) - candidate_height - 2 * layout.spacing())
        life_height = self._life_counter.sizeHint().height()
        battle_height = self._battle_status.sizeHint().height()
        state_height = (
            max(life_height, battle_height)
            if mode == "horizontal"
            else life_height + battle_height + gap
        )
        controls_height = min(
            state_height + self._turn_state.sizeHint().height() + layout.spacing(), controls_budget
        )
        if self._match_controls_scroll.height() != controls_height:
            self._match_controls_scroll.setFixedHeight(controls_height)

    def _choose_recognition_outline_color(self) -> None:
        color = QColorDialog.getColor(
            self._video.recognition_outline_color,
            self,
            tr(self._language, "recognition_outline_color_title"),
        )
        if color.isValid():
            self._video.set_recognition_outline_color(color)

    def set_language(self, language: Language) -> None:
        self._language = language
        self.setWindowTitle(tr(language, "window_title"))
        self._settings_button.setToolTip(tr(language, "settings"))
        self._settings_button.setAccessibleName(tr(language, "settings"))
        self._outline_color_action.setText(tr(language, "recognition_outline_color"))
        self._language_menu.setTitle(tr(language, "language"))
        self._card_zones_action.setText(tr(language, "card_zones"))
        self._recognition_zones_menu.setTitle(tr(language, "recognition_zones"))
        for key, action in self._recognition_zone_actions.items():
            action.setText(tr(language, key))
        self._language_actions[language].setChecked(True)
        self._input_label.setText(tr(language, "input"))
        self._candidate_label.setText(tr(language, "recognition_candidates"))
        self._update_setup_status()
        self._baseline_button.setText(tr(language, "auto_baseline"))
        mode = max(0, self._auto_mode.currentIndex())
        self._auto_mode.blockSignals(True)
        self._auto_mode.clear()
        for key in ("auto_manual", "auto_test", "auto_recognize"):
            self._auto_mode.addItem(tr(language, key))
        self._auto_mode.setCurrentIndex(mode)
        self._auto_mode.blockSignals(False)
        self._set_auto_status(self._auto_status_key, **self._auto_status_values)
        self._camera_button.setText(
            tr(language, "camera_stop" if self._camera.is_active else "camera_start")
        )
        self._video.set_language(language)
        self._life_counter.set_language(language)
        self._turn_state.set_language(language)
        self._battle_status.set_language(language)
        self._measure_match_controls()
        if not self._candidates:
            self._candidate_selector.blockSignals(True)
            self._candidate_selector.clear()
            self._candidate_selector.addItem(tr(language, "no_candidates"))
            self._candidate_selector.blockSignals(False)
            self._card_image.clear_image(tr(language, self._card_placeholder_key))
        self._set_status(self._status_key, **self._status_values)

    def _set_status(self, key: str, **values: Any) -> None:
        self._status_key = key
        self._status_values = values
        self._status.setText(tr(self._language, key, **values))

    def _start_indexing(self) -> None:
        self._index_worker = _IndexWorker(self._engine)
        self._index_worker.progress.connect(self._on_index_progress)
        self._index_worker.ready.connect(self._on_index_ready)
        self._index_worker.failed.connect(self._on_index_failed)
        self._index_worker.start()

    def _on_index_progress(self, current: int, total: int) -> None:
        self._set_status("preparing_progress", current=current, total=total)

    def _on_index_ready(self) -> None:
        self._index_ready = True
        self._set_status("ready", count=self._engine.indexed_variant_count)
        self._update_setup_status()

    def _on_index_failed(self, message: str) -> None:
        self._set_status("index_failed", message=message)

    def _toggle_camera(self) -> None:
        if self._camera.is_active:
            self._stop_camera()
            return

        device_id = self._camera_selector.currentData()
        if not isinstance(device_id, bytes):
            self._set_status("no_camera")
            return
        self._camera_selector.setEnabled(False)
        self._camera_button.setText(tr(self._language, "camera_stop"))
        self._set_status("connecting_camera", device=self._camera_selector.currentText())
        self._camera.start(device_id)

    def _stop_camera(self) -> None:
        self._invalidate_calibration()
        self._latest_frame = None
        self._camera.stop()
        self._camera_selector.setEnabled(self._camera_selector.count() > 0)
        self._camera_button.setText(tr(self._language, "camera_start"))
        self._set_status("camera_stopped")

    def _refresh_camera_devices(self) -> None:
        previous_id = self._camera.active_device_id or self._camera_selector.currentData()
        devices = self._camera.video_inputs()
        self._camera_selector.blockSignals(True)
        self._camera_selector.clear()
        for device in devices:
            self._camera_selector.addItem(device.name, device.device_id)
            self._camera_selector.setItemData(
                self._camera_selector.count() - 1,
                device.device_id.decode("utf-8", errors="replace"),
                Qt.ItemDataRole.ToolTipRole,
            )

        selected_index = next(
            (index for index, device in enumerate(devices) if device.device_id == previous_id),
            next((index for index, device in enumerate(devices) if device.is_default), 0),
        )
        if devices:
            self._camera_selector.setCurrentIndex(selected_index)
        self._camera_selector.blockSignals(False)
        self._camera_selector.setEnabled(bool(devices) and not self._camera.is_active)
        self._camera_button.setEnabled(bool(devices))

    def _on_camera_error(self, message: str) -> None:
        self._invalidate_calibration()
        self._latest_frame = None
        if message == "選択したカメラがWindows上で見つかりません。":
            self._set_status("selected_camera_missing")
        elif message == "カメラの開始に失敗しました。":
            self._set_status("camera_start_failed")
        else:
            self._set_status("camera_error", message=message)
        self._camera.stop()
        self._camera_selector.setEnabled(self._camera_selector.count() > 0)
        self._camera_button.setText(tr(self._language, "camera_start"))

    def _on_camera_opened(self, _message: str) -> None:
        self._invalidate_calibration()
        self._set_status("camera_in_use", device=self._camera_selector.currentText())

    def _on_frame(self, frame: Image) -> None:
        self._latest_frame = frame.copy()
        self._video.set_frame(frame)
        height, width = frame.shape[:2]
        if (self._setup is not None and self._setup.frame_size != (width, height)) or (
            self._calibration is not None and self._calibration.frame_size != (width, height)
        ):
            self._invalidate_calibration()
        if self._calibration is None:
            if self._setup is None:
                self._setup = GuidedSetup((width, height))
            self._advance_setup(frame, time.monotonic())
            return
        if (
            self._motion is None
            or self._auto_mode.currentIndex() == 0
            or not self._enabled_recognition_zones
        ):
            return
        now = time.monotonic()
        if now - self._motion_tick < 0.05:
            return
        self._motion_tick = now
        observation = self._motion.update(frame, now)
        if observation.state == "recalibrate":
            self._invalidate_calibration()
            self._set_auto_status("auto_recalibrate")
            return
        self._discard_changed_auto_regions()
        self._motion_outlines = [
            proposal
            for proposal in self._motion_outlines
            if self._motion.is_region_still(proposal.still_region)
        ]
        self._motion_outlines = (self._motion_outlines + list(observation.proposals))[-8:]
        self._video.set_motion_regions(
            tuple(proposal.recognition_regions[0] for proposal in self._motion_outlines)
        )
        if observation.regions:
            self._set_auto_status(
                "auto_changed",
                count=len(observation.regions),
                ratio=observation.changed_ratio * 100,
            )
            if self._auto_mode.currentIndex() == 2:
                if not self._auto_regions:
                    self._auto_change_mask = observation.change_mask
                    self._auto_attempts = 0
                    self._auto_previous = None
                    self._auto_found.clear()
                    self._auto_found_revisions.clear()
                elif observation.change_mask is not None:
                    self._auto_change_mask = (
                        observation.change_mask
                        if self._auto_change_mask is None
                        else cv2.bitwise_or(self._auto_change_mask, observation.change_mask)
                    )
                for proposal in observation.proposals:
                    region = proposal.still_region
                    if len(self._auto_regions) >= 8:
                        break
                    if region not in self._auto_regions:
                        self._auto_regions.append(region)
                        self._auto_proposals[region] = proposal
                        self._auto_region_revisions[region] = self._motion.region_revision(region)
        elif observation.state in ("moving", "settling") and not self._auto_regions:
            self._set_auto_status("auto_" + observation.state)
        elif self._auto_status_key in ("auto_moving", "auto_settling"):
            self._set_auto_status("auto_watching")
        self._schedule_auto_recognition(now)

    def _discard_changed_auto_regions(self) -> None:
        if self._motion is None:
            return
        first = self._auto_regions[0] if self._auto_regions else None
        self._auto_regions = [
            region
            for region in self._auto_regions
            if self._auto_region_revisions.get(region, self._motion.region_revision(region))
            == self._motion.region_revision(region)
        ]
        self._auto_region_revisions = {
            region: version
            for region, version in self._auto_region_revisions.items()
            if region in self._auto_regions
        }
        self._auto_proposals = {
            region: proposal
            for region, proposal in self._auto_proposals.items()
            if region in self._auto_regions
        }
        if first is not None and (not self._auto_regions or self._auto_regions[0] != first):
            self._auto_attempts = 0
            self._auto_previous = None
            self._auto_next_attempt = 0.0
        self._auto_found = [
            item
            for item in self._auto_found
            if self._motion.region_revision(self._auto_found_revisions[item.polygon][0])
            == self._auto_found_revisions[item.polygon][1]
        ]
        self._auto_found_revisions = {
            item.polygon: self._auto_found_revisions[item.polygon] for item in self._auto_found
        }

    def _set_auto_status(self, key: str, **values: Any) -> None:
        self._auto_status_key = key
        self._auto_status_values = values
        self._auto_status.setText(tr(self._language, key, **values))

    def _cancel_auto_requests(self) -> None:
        self._request_id += 1
        self._thread_pool.clear()
        self._auto_regions.clear()
        self._auto_proposals.clear()
        self._motion_outlines.clear()
        self._auto_region_revisions.clear()
        self._auto_change_mask = None
        self._auto_found.clear()
        self._auto_found_revisions.clear()
        self._auto_previous = None
        self._auto_job = None
        # Running workers finish normally; their generation/identity is checked.

    def _invalidate_calibration(self) -> None:
        self._setup = None
        self._setup_job = None
        self._back_capture_error = False
        self._video.set_setup_active(False)
        self._cancel_auto_requests()
        self._calibration = None
        self._motion = None
        self._clear_back_pattern(reset=False)
        self._update_setup_status()
        self._auto_mode.setCurrentIndex(0)
        self._auto_mode.setEnabled(False)
        self._baseline_button.setEnabled(False)
        self._video.set_motion_regions(())
        self._video.set_selection(None)
        self._set_auto_status("guided_required")

    def _apply_calibration(self, calibration: CardCalibration) -> None:
        self._setup = None
        self._setup_job = None
        self._video.set_setup_active(False)
        self._calibration = calibration
        self._update_setup_status()
        self._clear_back_pattern(reset=False)
        self._auto_mode.setEnabled(True)
        self._baseline_button.setEnabled(True)
        self._auto_mode.setCurrentIndex(1)
        self._reset_auto_baseline()

    def _change_auto_mode(self, _index: int) -> None:
        self._reset_auto_baseline()

    def _change_recognition_zones(self, _checked: bool) -> None:
        self._enabled_recognition_zones = frozenset(
            key for key, action in self._recognition_zone_actions.items() if action.isChecked()
        )
        self._video.set_recognition_zones(self._enabled_recognition_zones)
        if self._calibration is not None:
            self._reset_auto_baseline()

    def _reset_auto_baseline(self) -> None:
        self._cancel_auto_requests()
        known_backs = (self._back_sample_region,) if self._back_sample_region is not None else ()
        self._motion = (
            MotionDetector(
                self._calibration,
                back_pattern=self._back_pattern,
                known_backs=known_backs,
                allowed_regions=automatic_card_regions(
                    self._calibration.frame_size, self._enabled_recognition_zones
                ),
            )
            if self._calibration
            else None
        )
        self._motion_tick = 0.0
        self._video.set_motion_regions(())
        if self._calibration is not None:
            short, long = self._calibration.card_size
            if self._auto_mode.currentIndex() == 0:
                self._set_auto_status("auto_paused")
            elif not self._enabled_recognition_zones:
                self._set_auto_status("auto_no_zones")
            else:
                self._set_auto_status("auto_ready", short=short, long=long)

    def _schedule_auto_recognition(self, now: float) -> None:
        if (
            not self._auto_regions
            or self._auto_job is not None
            or self._motion is None
            or self._calibration is None
            or self._thread_pool.activeThreadCount() > 0
            or not self._index_ready
            or now < self._auto_next_attempt
            or self._latest_frame is None
        ):
            return
        if not self._motion.is_region_still(self._auto_regions[0]):
            return
        self._request_id += 1
        region = self._auto_regions[0]
        proposal = self._auto_proposals.get(region)
        self._auto_job = (
            self._request_id,
            self._motion,
            region,
            self._motion.region_revision(region),
        )
        self._auto_attempts += 1
        task = _RecognitionTask(
            self._request_id,
            self._engine,
            self._latest_frame.copy(),
            None,
            self._auto_regions[0],
            self._calibration.card_size,
            self._auto_change_mask,
            proposal.recognition_regions if proposal is not None else None,
            allowed_regions=automatic_card_regions(
                self._calibration.frame_size, self._enabled_recognition_zones
            ),
        )
        task.signals.completed.connect(self._on_recognition_completed)
        task.signals.failed.connect(self._on_recognition_failed)
        self._set_auto_status("auto_checking")
        self._thread_pool.start(task)

    def _complete_auto_recognition(self, request_id: int, result: RecognitionResult) -> None:
        job = self._auto_job
        self._auto_job = None
        if (
            job is None
            or request_id != self._request_id
            or job[1] is not self._motion
            or not self._auto_regions
            or job[2] != self._auto_regions[0]
            or job[3] != self._motion.region_revision(job[2])
            or self._auto_mode.currentIndex() != 2
        ):
            return
        candidate = result.primary if result.is_confident else None
        previous = self._auto_previous
        self._auto_previous = candidate
        same = False
        if candidate is not None and previous is not None:
            first = candidate.polygon
            second = previous.polygon
            distance = math.hypot(
                sum(p[0] for p in first) / 4 - sum(p[0] for p in second) / 4,
                sum(p[1] for p in first) / 4 - sum(p[1] for p in second) / 4,
            )
            tolerance = self._calibration.card_size[0] * 0.25 if self._calibration else 20
            same = candidate.card.code == previous.card.code and distance < tolerance
        if same and candidate is not None:
            self._auto_found.append(candidate)
            self._auto_found_revisions[candidate.polygon] = (job[2], job[3])
        if same or self._auto_attempts >= 3:
            finished = self._auto_regions.pop(0)
            self._auto_region_revisions.pop(finished, None)
            self._auto_proposals.pop(finished, None)
            self._auto_attempts = 0
            self._auto_previous = None
        self._auto_next_attempt = time.monotonic() + 0.2
        if self._auto_regions:
            return
        if len(self._auto_found) == 1:
            self._display_recognition(
                RecognitionResult(tuple(self._auto_found), result.elapsed_ms, True)
            )
            self._set_auto_status("auto_confirmed")
        elif self._auto_found:
            self._candidates = tuple(self._auto_found)
            self._candidate_selector.blockSignals(True)
            self._candidate_selector.clear()
            for item in self._candidates:
                self._candidate_selector.addItem(f"{item.card.code}  {item.card.name}")
            self._candidate_selector.setCurrentIndex(-1)
            self._candidate_selector.setEnabled(True)
            self._candidate_selector.blockSignals(False)
            self._set_auto_status("auto_multiple", count=len(self._auto_found))
        else:
            self._set_auto_status("auto_uncertain")

    def _recognize_at(self, x: float, y: float) -> None:
        click = (x, y)
        self._submit_recognition(click, None)

    def _recognize_region(self, region: Polygon) -> None:
        center = (
            sum(point[0] for point in region) / 4,
            sum(point[1] for point in region) / 4,
        )
        self._submit_recognition(center, region)

    def _set_back_status(self, key: str) -> None:
        self._back_status_key = key
        self._back_status.setText(tr(self._language, key))

    def _update_setup_status(self) -> None:
        stage = self._setup.stage if self._setup is not None else None
        self._setup_steps.set_stage(stage, self._language)
        registering = self._calibration is None and stage != SetupStage.READY
        self._image_area.setCurrentWidget(self._setup_panel if registering else self._card_image)
        self._auto_status.setVisible(not registering)
        calibration = self._setup.calibration if self._setup is not None else self._calibration
        key = "guided_wait_camera" if stage is None else "guided_" + stage.value
        self._setup_title.setText(tr(self._language, key))
        instruction = key + "_instructions"
        self._setup_instruction.setText(tr(self._language, instruction))
        hint_key = "guided_start_hint" if stage is None else "guided_auto_hint"
        if stage == SetupStage.FRONT and not self._index_ready:
            hint_key = "guided_index"
        capture_error = stage == SetupStage.BACK and self._back_capture_error
        if capture_error:
            hint_key = "guided_back_capture_error"
        self._setup_hint.setText(("" if capture_error else "●  ") + tr(self._language, hint_key))
        self._setup_hint.setVisible(stage in (None, SetupStage.FRONT) or capture_error)
        if self._setup_hint.property("error") != capture_error:
            self._setup_hint.setProperty("error", capture_error)
            self._setup_hint.style().unpolish(self._setup_hint)
            self._setup_hint.style().polish(self._setup_hint)
        self._confirm_back_button.setText(tr(self._language, "guided_back_confirm"))
        self._confirm_back_button.setVisible(stage == SetupStage.BACK)
        region = self._setup.back_capture_region if self._setup is not None else None
        self._confirm_back_button.setEnabled(
            stage == SetupStage.BACK
            and region is not None
            and self._latest_frame is not None
            and all(
                0 <= x <= self._latest_frame.shape[1] and 0 <= y <= self._latest_frame.shape[0]
                for x, y in region
            )
        )
        if calibration is None:
            self._size_status.setText(tr(self._language, "guided_size_pending"))
        else:
            short, long = calibration.card_size
            self._size_status.setText(tr(self._language, "size_selected", short=short, long=long))
        if self._back_pattern is None:
            self._back_status.setText(tr(self._language, "guided_back_pending"))
        else:
            mode_key = (
                "back_solid" if self._back_pattern.mode.value == "solid" else "back_patterned"
            )
            self._back_status.setText(
                tr(self._language, "guided_back_registered", mode=tr(self._language, mode_key))
            )

    def _advance_setup(self, frame: Image, now: float) -> None:
        setup = self._setup
        assert setup is not None
        setup.observe(frame, now)
        self._video.set_setup_active(True)
        self._update_setup_status()
        self._video.set_selection(
            None,
            analysis_region=(
                setup.back_capture_region if setup.stage == SetupStage.BACK else setup.guide
            ),
        )
        if (
            not self._index_ready
            or self._setup_job is not None
            or self._thread_pool.activeThreadCount() > 0
        ):
            return
        request = setup.request(frame, now)
        if request is None:
            return
        self._request_id += 1
        self._setup_job = (self._request_id, setup, request)
        task = _RecognitionTask(self._request_id, self._engine, request.frame, None, request.region)
        task.signals.completed.connect(self._on_recognition_completed)
        task.signals.failed.connect(self._on_recognition_failed)
        self._thread_pool.start(task)

    def _complete_setup_recognition(self, request_id: int, result: RecognitionResult) -> None:
        job = self._setup_job
        self._setup_job = None
        if job is None or request_id != self._request_id or job[1] is not self._setup:
            return
        setup = job[1]
        previous_stage = setup.stage
        setup.complete(job[2], result)
        if previous_stage == SetupStage.FRONT and setup.stage == SetupStage.BACK:
            # Registration cards may reveal the deck; keep them out of the result UI.
            self._clear_result()
            assert setup.front is not None
            self._video.set_selection(None, analysis_region=setup.back_capture_region)
        self._update_setup_status()

    def _confirm_setup_back(self) -> None:
        setup = self._setup
        if setup is None or setup.stage != SetupStage.BACK or self._latest_frame is None:
            return
        try:
            setup.capture_back(self._latest_frame)
        except ValueError:
            self._back_capture_error = True
            self._update_setup_status()
            return
        self._back_capture_error = False
        self._clear_result()
        assert setup.calibration is not None
        self._apply_calibration(setup.calibration)
        assert setup.pattern is not None and setup.back_region is not None
        self._register_card_back(setup.pattern, setup.back_region)
        self._setup = setup
        self._video.set_selection(None)
        self._auto_mode.setCurrentIndex(2)
        self._reset_auto_baseline()
        self._update_setup_status()

    def _register_card_back(self, pattern: CardBackPattern, region: Polygon) -> None:
        self._back_pattern, self._back_sample_region = pattern, region
        rgb = cv2.cvtColor(pattern.image, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        image = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888)
        self._back_preview.setPixmap(
            QPixmap.fromImage(image.copy()).scaled(
                36,
                54,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self._set_back_status("back_registered")
        self._reset_auto_baseline()
        self._update_setup_status()

    def _clear_back_pattern(self, *, reset: bool = True) -> None:
        self._back_pattern = None
        self._back_sample_region = None
        self._back_preview.clear()
        self._set_back_status("back_unset")
        if reset:
            self._reset_auto_baseline()

    def _submit_recognition(self, click: Point, region: Polygon | None) -> None:
        if self._setup is not None and self._setup.stage != SetupStage.READY:
            return
        if self._auto_mode.currentIndex() != 0:
            self._auto_mode.setCurrentIndex(0)
        self._cancel_auto_requests()
        self._last_click = click
        self._last_region = region
        self._video.set_selection(click, analysis_region=region)
        if not self._index_ready:
            self._set_status("wait_for_images")
            return
        if self._latest_frame is None:
            self._set_status("start_camera_first")
            return

        self._request_id += 1
        task = _RecognitionTask(
            self._request_id,
            self._engine,
            self._latest_frame.copy(),
            click,
            region,
        )
        task.signals.completed.connect(self._on_recognition_completed)
        task.signals.failed.connect(self._on_recognition_failed)
        self._set_status("recognizing_region" if region is not None else "recognizing_click")
        self._thread_pool.start(task)

    def _on_recognition_completed(self, request_id: int, result: RecognitionResult) -> None:
        if self._setup_job is not None and self._setup_job[0] == request_id:
            self._complete_setup_recognition(request_id, result)
            return
        if self._auto_job is not None and self._auto_job[0] == request_id:
            self._complete_auto_recognition(request_id, result)
            return
        if request_id != self._request_id:
            return
        self._display_recognition(result)

    def _display_recognition(self, result: RecognitionResult) -> None:
        self._candidates = result.candidates
        self._candidate_selector.blockSignals(True)
        self._candidate_selector.clear()
        if not result.candidates:
            self._candidate_selector.addItem(tr(self._language, "no_candidates"))
            self._candidate_selector.setEnabled(False)
            self._candidate_selector.blockSignals(False)
            self._clear_result()
            self._set_status("not_recognized")
            return

        for candidate in result.candidates:
            self._candidate_selector.addItem(f"{candidate.card.code}  {candidate.card.name}")
        self._candidate_selector.setEnabled(True)
        self._candidate_selector.setCurrentIndex(0)
        self._candidate_selector.blockSignals(False)
        self._show_candidate(0)
        guidance = "" if result.is_confident else tr(self._language, "check_candidates")
        self._set_status("recognition_complete", guidance=guidance, elapsed=result.elapsed_ms)

    def _on_recognition_failed(self, request_id: int, message: str) -> None:
        if self._setup_job is not None and self._setup_job[0] == request_id:
            self._setup_job[1].failed()
            self._setup_job = None
            self._set_status("recognition_failed", message=message)
            return
        if self._auto_job is not None and self._auto_job[0] == request_id:
            self._complete_auto_recognition(request_id, RecognitionResult((), 0, False))
            return
        if request_id == self._request_id:
            self._video.set_selection(None)
            self._set_status("recognition_failed", message=message)

    def _show_candidate(self, row: int) -> None:
        if row < 0 or row >= len(self._candidates):
            return
        candidate = self._candidates[row]
        pixmap = QPixmap(str(candidate.reference_path))
        self._card_image.set_source_pixmap(pixmap)
        self._video.set_selection(None, candidate.polygon)

    def _clear_result(self) -> None:
        self._candidates = ()
        self._candidate_selector.blockSignals(True)
        self._candidate_selector.clear()
        self._candidate_selector.addItem(tr(self._language, "no_candidates"))
        self._candidate_selector.setEnabled(False)
        self._candidate_selector.blockSignals(False)
        self._card_placeholder_key = "no_recognition_result"
        self._card_image.clear_image(tr(self._language, self._card_placeholder_key))
        self._video.set_selection(None)

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_camera()
        if self._index_worker is not None and self._index_worker.isRunning():
            self._index_worker.requestInterruption()
            self._index_worker.wait(5_000)
        self._thread_pool.waitForDone(5_000)
        event.accept()
