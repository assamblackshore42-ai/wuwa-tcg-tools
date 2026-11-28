import sys
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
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
