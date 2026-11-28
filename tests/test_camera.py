from unittest.mock import Mock

import numpy as np
import pytest
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QColor, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QApplication

from wuwatcg_assistant import camera
from wuwatcg_assistant.camera import select_highest_quality_format, video_frame_to_bgr
from wuwatcg_assistant.directshow import DirectShowDevice


class StubResolution:
    def __init__(self, width: int, height: int) -> None:
        self._width = width
        self._height = height

    def width(self) -> int:
        return self._width

    def height(self) -> int:
        return self._height


class StubCameraFormat:
    def __init__(self, width: int, height: int, max_fps: float) -> None:
        self._resolution = StubResolution(width, height)
        self._max_fps = max_fps

    def resolution(self) -> StubResolution:
        return self._resolution

    def maxFrameRate(self) -> float:  # noqa: N802
        return self._max_fps


def test_highest_quality_camera_format_prefers_resolution_then_frame_rate() -> None:
    full_hd_30 = StubCameraFormat(1920, 1080, 30.0)
    full_hd_60 = StubCameraFormat(1920, 1080, 60.0)
    ultra_hd_30 = StubCameraFormat(3840, 2160, 30.0)

    selected = select_highest_quality_format([full_hd_30, ultra_hd_30, full_hd_60])

    assert selected is ultra_hd_30


def test_highest_quality_camera_format_prefers_frame_rate_at_same_resolution() -> None:
    full_hd_30 = StubCameraFormat(1920, 1080, 30.0)
    full_hd_60 = StubCameraFormat(1920, 1080, 60.0)

    selected = select_highest_quality_format([full_hd_30, full_hd_60])

    assert selected is full_hd_60


def test_highest_quality_camera_format_handles_device_without_formats() -> None:
    assert select_highest_quality_format([]) is None


def test_qt_video_frame_is_converted_to_opencv_bgr() -> None:
    image = QImage(3, 2, QImage.Format.Format_RGBA8888)
    image.fill(QColor(255, 0, 0))

    frame = video_frame_to_bgr(QVideoFrame(image))

    assert frame is not None
    assert frame.shape == (2, 3, 3)
    assert np.array_equal(frame[0, 0], np.asarray([0, 0, 255], dtype=np.uint8))


def test_selector_includes_qt_and_directshow_devices(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = Mock()
    native.id.return_value = QByteArray(b"qt-camera")
    native.description.return_value = "USB Camera"
    native.isDefault.return_value = True
    monkeypatch.setattr(camera.QMediaDevices, "videoInputs", lambda: [native])
    monkeypatch.setattr(
        camera,
        "enumerate_directshow_devices",
        lambda: (DirectShowDevice(b"dshow:name:OBS", "OBS Virtual Camera", 2),),
    )
    controller = camera.CameraController()
    assert controller.video_inputs() == (
        camera.VideoInputDevice(b"qt-camera", "USB Camera", True),
        camera.VideoInputDevice(b"dshow:name:OBS", "OBS Virtual Camera (DirectShow)", False),
    )


def test_directshow_enumeration_failure_preserves_qt_devices(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = Mock()
    native.id.return_value = QByteArray(b"qt-camera")
    native.description.return_value = "USB Camera"
    native.isDefault.return_value = True
    monkeypatch.setattr(camera.QMediaDevices, "videoInputs", lambda: [native])
    monkeypatch.setattr(camera, "enumerate_directshow_devices", Mock(side_effect=OSError("driver")))
    assert camera.CameraController().video_inputs() == (
        camera.VideoInputDevice(b"qt-camera", "USB Camera", True),
    )


def test_directshow_delivers_first_frame_then_stops_and_discards_old_session(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = Mock(), Mock()
    frame = np.zeros((2, 3, 3), dtype=np.uint8)
    first.take_update.return_value = (frame, None)
    second.take_update.return_value = (None, None)
    factory = Mock(side_effect=[first, second])
    monkeypatch.setattr(camera, "DirectShowCapture", factory)
    controller = camera.CameraController()
    opened, received = Mock(), Mock()
    controller.camera_opened.connect(opened)
    controller.frame_ready.connect(received)
    try:
        controller.start(b"dshow:name:OBS")
        assert controller.is_active
        assert controller.active_device_id == b"dshow:name:OBS"
        first.start.assert_called_once()
        opened.assert_not_called()
        controller._poll_directshow()
        controller._poll_directshow()
        opened.assert_called_once()
        assert received.call_count == 2
        assert received.call_args.args[0] is frame
        controller.start(b"dshow:name:Other")
        first.stop.assert_called_once()
        controller._poll_directshow()
        assert received.call_count == 2
    finally:
        controller.stop()
    second.stop.assert_called_once()
    assert not controller.is_active
    assert controller.active_device_id is None
    assert not controller._directshow_timer.isActive()


@pytest.mark.parametrize("failure", ["カメラ切断", "timeout"])
def test_directshow_error_and_timeout_restore_inactive_state(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    worker = Mock()
    worker.take_update.return_value = (None, None if failure == "timeout" else failure)
    monkeypatch.setattr(camera, "DirectShowCapture", Mock(return_value=worker))
    monkeypatch.setattr(camera.time, "monotonic", Mock(side_effect=[1.0, 12.0]))
    controller = camera.CameraController()
    errors = Mock()
    controller.camera_error.connect(errors)
    controller.start(b"dshow:name:OBS")
    controller._poll_directshow()
    errors.assert_called_once()
    assert not controller.is_active
    assert controller.active_device_id is None
    worker.stop.assert_called_once()


def test_qt_camera_start_and_stop_keep_existing_backend(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native, qt_camera = Mock(), Mock()
    native.id.return_value = QByteArray(b"qt-camera")
    native.videoFormats.return_value = []
    monkeypatch.setattr(camera.CameraController, "_find_device", Mock(return_value=native))
    monkeypatch.setattr(camera, "QCamera", Mock(return_value=qt_camera))
    factory = Mock()
    monkeypatch.setattr(camera, "DirectShowCapture", factory)
    controller = camera.CameraController()
    controller._capture_session = Mock()
    controller.start(b"qt-camera")
    qt_camera.start.assert_called_once()
    factory.assert_not_called()
    assert controller.is_active
    controller.stop()
    qt_camera.stop.assert_called_once()
    qt_camera.deleteLater.assert_called_once()
    assert not controller.is_active
