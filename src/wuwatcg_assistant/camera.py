from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import cv2
import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import (
    QCamera,
    QCameraDevice,
    QMediaCaptureSession,
    QMediaDevices,
    QVideoFrame,
    QVideoSink,
)

from .directshow import DIRECTSHOW_PREFIX, DirectShowCapture, enumerate_directshow_devices

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VideoInputDevice:
    device_id: bytes
    name: str
    is_default: bool


class CameraFormatLike(Protocol):
    def resolution(self) -> Any: ...

    def maxFrameRate(self) -> float: ...  # noqa: N802


def select_highest_quality_format[CameraFormatT: CameraFormatLike](
    formats: Iterable[CameraFormatT],
) -> CameraFormatT | None:
    """Select the largest advertised frame size, then the highest frame rate."""

    return max(
        formats,
        key=lambda camera_format: (
            camera_format.resolution().width() * camera_format.resolution().height(),
            camera_format.maxFrameRate(),
            camera_format.resolution().width(),
            camera_format.resolution().height(),
        ),
        default=None,
    )


class CameraController(QObject):
    frame_ready = Signal(object)
    camera_error = Signal(str)
    camera_opened = Signal(str)
    devices_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._media_devices = QMediaDevices(self)
        self._media_devices.videoInputsChanged.connect(self.devices_changed)
        self._capture_session = QMediaCaptureSession(self)
        self._video_sink = QVideoSink(self)
        self._video_sink.videoFrameChanged.connect(self._on_video_frame)
        self._capture_session.setVideoSink(self._video_sink)
        self._camera: QCamera | None = None
        self._active_device_id: bytes | None = None
        self._directshow: DirectShowCapture | None = None
        self._directshow_names: dict[bytes, str] = {}
        self._directshow_received_frame = False
        self._directshow_last_frame_at = 0.0
        self._directshow_timer = QTimer(self)
        self._directshow_timer.setInterval(33)
        self._directshow_timer.timeout.connect(self._poll_directshow)

    @property
    def is_active(self) -> bool:
        return self._camera is not None or self._directshow is not None

    @property
    def active_device_id(self) -> bytes | None:
        return self._active_device_id

    def video_inputs(self) -> tuple[VideoInputDevice, ...]:
        qt_devices = tuple(
            VideoInputDevice(
                device_id=bytes(device.id().data()),
                name=device.description(),
                is_default=device.isDefault(),
            )
            for device in QMediaDevices.videoInputs()
        )
        try:
            directshow_devices = enumerate_directshow_devices()
        except (OSError, RuntimeError):
            logger.exception("DirectShow camera enumeration failed")
            directshow_devices = ()
        self._directshow_names = {device.device_id: device.name for device in directshow_devices}
        return qt_devices + tuple(
            VideoInputDevice(device.device_id, f"{device.name} (DirectShow)", False)
            for device in directshow_devices
        )

    def start(self, device_id: bytes) -> None:
        self.stop()
        if device_id.startswith(DIRECTSHOW_PREFIX):
            self._active_device_id = device_id
            self._directshow_received_frame = False
            self._directshow_last_frame_at = time.monotonic()
            self._directshow = DirectShowCapture(device_id)
            self._directshow.start()
            self._directshow_timer.start()
            return
        camera_device = self._find_device(device_id)
        if camera_device is None:
            self.camera_error.emit("選択したカメラがWindows上で見つかりません。")
            return

        camera = QCamera(camera_device, self)
        camera.errorOccurred.connect(self._on_camera_error)
        camera.activeChanged.connect(self._on_active_changed)
        camera_format = select_highest_quality_format(camera_device.videoFormats())
        if camera_format is not None:
            camera.setCameraFormat(camera_format)
        self._camera = camera
        self._active_device_id = bytes(camera_device.id().data())
        self._capture_session.setCamera(camera)
        camera.start()

    def stop(self) -> None:
        self._directshow_timer.stop()
        directshow, self._directshow = self._directshow, None
        self._active_device_id = None
        if directshow is not None:
            directshow.stop()
        if self._camera is None:
            return
        camera = self._camera
        self._camera = None
        self._active_device_id = None
        camera.stop()
        self._capture_session.setCamera(None)  # type: ignore[arg-type]
        camera.deleteLater()

    @Slot()
    def _poll_directshow(self) -> None:
        worker = self._directshow
        if worker is None:
            return
        frame, error = worker.take_update()
        now = time.monotonic()
        if error is None and frame is None and now - self._directshow_last_frame_at >= 10:
            error = "DirectShowカメラから10秒間映像を取得できませんでした。"
        if error is not None:
            self.stop()
            self.camera_error.emit(error)
            return
        if frame is None:
            return
        self._directshow_last_frame_at = now
        if not self._directshow_received_frame:
            self._directshow_received_frame = True
            name = self._directshow_names.get(self._active_device_id or b"", "DirectShow")
            height, width = frame.shape[:2]
            self.camera_opened.emit(f"{name} を使用中 ({width}x{height})")
        if self._directshow is worker:
            self.frame_ready.emit(frame)

    def _find_device(self, device_id: bytes) -> QCameraDevice | None:
        return next(
            (
                device
                for device in QMediaDevices.videoInputs()
                if bytes(device.id().data()) == device_id
            ),
            None,
        )

    @Slot(QVideoFrame)
    def _on_video_frame(self, frame: QVideoFrame) -> None:
        image = video_frame_to_bgr(frame)
        if image is not None:
            self.frame_ready.emit(image)

    @Slot(QCamera.Error, str)
    def _on_camera_error(self, error: QCamera.Error, message: str) -> None:
        if error != QCamera.Error.NoError:
            self.camera_error.emit(message or "カメラの開始に失敗しました。")

    @Slot(bool)
    def _on_active_changed(self, active: bool) -> None:
        if not active or self._camera is None:
            return
        device = self._camera.cameraDevice()
        camera_format = self._camera.cameraFormat()
        resolution = camera_format.resolution()
        if resolution.isValid():
            fps = camera_format.maxFrameRate()
            self.camera_opened.emit(
                f"{device.description()} を使用中 "
                f"({resolution.width()}x{resolution.height()} / {fps:g}fps)"
            )
            return
        self.camera_opened.emit(f"{device.description()} を使用中")


def video_frame_to_bgr(frame: QVideoFrame) -> NDArray[Any] | None:
    """Copy a Qt video frame into an OpenCV BGR image."""

    if not frame.isValid():
        return None
    image = frame.toImage()
    if image.isNull():
        return None
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    height = rgba.height()
    width = rgba.width()
    bytes_per_line = rgba.bytesPerLine()
    buffer = np.frombuffer(rgba.bits(), dtype=np.uint8, count=rgba.sizeInBytes())
    rows = buffer.reshape(height, bytes_per_line)
    pixels = rows[:, : width * 4].reshape(height, width, 4)
    return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR).copy()
