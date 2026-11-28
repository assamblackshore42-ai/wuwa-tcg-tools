from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass

import cv2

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
