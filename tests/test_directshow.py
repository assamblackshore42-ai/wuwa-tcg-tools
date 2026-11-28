import sys
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock, call

import cv2
import numpy as np
import pytest

from wuwatcg_assistant import directshow


def install_enumerator(monkeypatch: pytest.MonkeyPatch, cameras: list[SimpleNamespace]) -> Mock:
    enumerate_cameras = Mock(return_value=cameras)
    monkeypatch.setattr(directshow.sys, "platform", "win32")
    monkeypatch.setitem(
        sys.modules, "cv2_enumerate_cameras", SimpleNamespace(enumerate_cameras=enumerate_cameras)
    )
    return enumerate_cameras


def test_enumeration_uses_directshow_and_keeps_obs_without_device_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enumerate_cameras = install_enumerator(
        monkeypatch,
        [
            SimpleNamespace(index=0, name="USB camera", path="usb-device"),
            SimpleNamespace(index=2, name="OBS Virtual Camera", path=""),
        ],
    )
    devices = directshow.enumerate_directshow_devices()
    enumerate_cameras.assert_called_once_with(cv2.CAP_DSHOW)
    assert devices == (
        directshow.DirectShowDevice(b"dshow:path:usb-device", "USB camera", 0),
        directshow.DirectShowDevice(b"dshow:name:OBS Virtual Camera", "OBS Virtual Camera", 2),
    )


def test_device_identity_survives_index_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    camera = SimpleNamespace(index=2, name="OBS Virtual Camera", path=None)
    install_enumerator(monkeypatch, [camera])
    before = directshow.enumerate_directshow_devices()[0]
    camera.index = 0
    after = directshow.enumerate_directshow_devices()[0]
    assert after.device_id == before.device_id
    assert after.index == 0


def test_ambiguous_pathless_names_are_not_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    install_enumerator(
        monkeypatch,
        [SimpleNamespace(index=index, name="Virtual camera", path="") for index in range(2)],
    )
    assert directshow.enumerate_directshow_devices() == ()


def test_non_windows_does_not_import_windows_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(directshow.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "cv2_enumerate_cameras", None)
    assert directshow.enumerate_directshow_devices() == ()


def test_capture_resolves_current_index_and_releases_on_read_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_enumerator(monkeypatch, [SimpleNamespace(index=3, name="OBS Virtual Camera", path="")])
    released = Event()
    frame = np.zeros((2, 3, 3), dtype=np.uint8)
    native = Mock()
    native.isOpened.return_value = True
    native.set.return_value = False  # Unsupported size must not prevent capture.
    native.read.side_effect = [(True, frame), (False, None)]
    native.release.side_effect = released.set
    factory = Mock(return_value=native)
    monkeypatch.setattr(directshow.cv2, "VideoCapture", factory)
    worker = directshow.DirectShowCapture(b"dshow:name:OBS Virtual Camera")
    worker.start()
    try:
        assert released.wait(2)
        actual_frame, error = worker.take_update()
        factory.assert_called_once_with(3, cv2.CAP_DSHOW)
        assert native.set.call_args_list == [
            call(cv2.CAP_PROP_FRAME_WIDTH, 1920),
            call(cv2.CAP_PROP_FRAME_HEIGHT, 1080),
        ]
        assert actual_frame is frame
        assert error is not None and "映像を取得" in error
        assert worker.take_update() == (None, None)
        native.release.assert_called_once()
    finally:
        worker.stop()


def test_missing_device_does_not_open_a_different_camera(monkeypatch: pytest.MonkeyPatch) -> None:
    install_enumerator(monkeypatch, [])
    factory = Mock()
    monkeypatch.setattr(directshow.cv2, "VideoCapture", factory)
    worker = directshow.DirectShowCapture(b"dshow:name:OBS Virtual Camera")
    worker.start()
    worker._thread.join(timeout=2)
    assert worker.take_update() == (None, "選択したカメラがWindows上で見つかりません。")
    factory.assert_not_called()
    worker.stop()


def test_open_failure_releases_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    install_enumerator(monkeypatch, [SimpleNamespace(index=2, name="OBS", path="obs")])
    native = Mock()
    native.isOpened.return_value = False
    monkeypatch.setattr(directshow.cv2, "VideoCapture", Mock(return_value=native))
    worker = directshow.DirectShowCapture(b"dshow:path:obs")
    worker.start()
    worker._thread.join(timeout=2)
    _, error = worker.take_update()
    assert error is not None and "開始できません" in error
    native.release.assert_called_once()
    native.read.assert_not_called()
    worker.stop()


def test_stop_during_blocked_read_releases_on_capture_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_enumerator(monkeypatch, [SimpleNamespace(index=2, name="OBS", path="obs")])
    reading, unblock, released = Event(), Event(), Event()
    thread_ids = []

    def read() -> tuple[bool, None]:
        thread_ids.append(get_ident())
        reading.set()
        unblock.wait(5)
        return False, None

    def release() -> None:
        thread_ids.append(get_ident())
        released.set()

    native = Mock()
    native.isOpened.return_value = True
    native.read.side_effect = read
    native.release.side_effect = release
    monkeypatch.setattr(directshow.cv2, "VideoCapture", Mock(return_value=native))
    worker = directshow.DirectShowCapture(b"dshow:path:obs")
    worker.start()
    try:
        assert reading.wait(2)
        worker.stop()
        native.release.assert_not_called()
    finally:
        unblock.set()
        assert released.wait(2)
        worker.stop()
    assert thread_ids[0] == thread_ids[1] != get_ident()
    assert worker.take_update() == (None, None)
