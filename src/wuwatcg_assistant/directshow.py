from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from threading import Event, Lock, Thread
from typing import Any

import cv2
from numpy.typing import NDArray

DIRECTSHOW_PREFIX = b"dshow:"


@dataclass(frozen=True, slots=True)
class DirectShowDevice:
    device_id: bytes
    name: str
    index: int


def enumerate_directshow_devices() -> tuple[DirectShowDevice, ...]:
    """Enumerate without opening cameras; indices belong only to this snapshot."""
    if sys.platform != "win32":
        return ()

    from cv2_enumerate_cameras import enumerate_cameras

    cameras = enumerate_cameras(cv2.CAP_DSHOW)
    names = Counter(camera.name for camera in cameras)
    devices = []
    for camera in cameras:
        if camera.path:
            identity = "path:" + camera.path
        elif names[camera.name] == 1:
            # Software filters such as OBS do not always expose a device path.
            identity = "name:" + camera.name
        else:
            # Never silently select another same-named camera after reordering.
            continue
        devices.append(
            DirectShowDevice(
                DIRECTSHOW_PREFIX + identity.encode("utf-8"), camera.name, camera.index
            )
        )
    return tuple(devices)


class DirectShowCapture:
    """Own OpenCV on one thread and retain at most one frame for the UI.

    Drivers may block inside open/read. Stop never releases a capture from a
    competing thread; a daemon worker releases it as soon as the call returns.
    """

    def __init__(self, device_id: bytes) -> None:
        self._device_id = device_id
        self._stopped = Event()
        self._lock = Lock()
        self._frame: NDArray[Any] | None = None
        self._error: str | None = None
        self._thread = Thread(target=self._run, name="DirectShow capture", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        # Bound the UI delay even if a driver is stuck. The controller discards
        # this worker, so late frames cannot leak into a subsequent session.
        self._thread.join(timeout=0.2)

    def take_update(self) -> tuple[NDArray[Any] | None, str | None]:
        with self._lock:
            frame, error = self._frame, self._error
            self._frame = None
            self._error = None
        return frame, error

    def _run(self) -> None:
        capture = None
        try:
            # Re-resolve the index immediately before opening: USB changes can
            # reorder indices after the selector was populated.
            device = next(
                (d for d in enumerate_directshow_devices() if d.device_id == self._device_id),
                None,
            )
            if device is None:
                raise RuntimeError("選択したカメラがWindows上で見つかりません。")
            if self._stopped.is_set():
                return
            capture = cv2.VideoCapture(device.index, cv2.CAP_DSHOW)
            if not capture.isOpened():
                raise RuntimeError(f"{device.name} をDirectShowで開始できませんでした。")
            # OpenCV otherwise negotiates 640x480 even with OBS. Request enough
            # detail for card recognition; unsupported requests keep a driver's
            # available format. Frame dimensions remain the source of truth.
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
            while not self._stopped.is_set():
                success, frame = capture.read()
                if not success or frame is None or frame.size == 0:
                    raise RuntimeError(f"{device.name} の映像を取得できませんでした。")
                with self._lock:
                    self._frame = frame
                # Some virtual devices return immediately; bound CPU usage.
                self._stopped.wait(1 / 60)
        except Exception as error:
            if not self._stopped.is_set():
                with self._lock:
                    self._error = str(error)
        finally:
            if capture is not None:
                capture.release()
