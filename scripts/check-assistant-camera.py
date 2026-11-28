"""List assistant cameras, or receive three frames without saving any images."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from numpy.typing import NDArray
from PySide6.QtCore import QCoreApplication, QTimer

from wuwatcg_assistant.camera import CameraController


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", help="Exact camera name from the list, including its suffix")
    args = parser.parse_args()
    application = QCoreApplication(sys.argv)
    controller = CameraController()
    devices = controller.video_inputs()
    for device in devices:
        print(device.name, flush=True)
    if args.camera is None:
        return 0
    matches = [device for device in devices if device.name == args.camera]
    if len(matches) != 1:
        print("Specify exactly one listed camera with --camera.", file=sys.stderr)
        return 1

    count = 0
    result = 1

    def on_frame(frame: NDArray[Any]) -> None:
        nonlocal count, result
        count += 1
        if count == 3:
            height, width = frame.shape[:2]
            print(f"Received {count} frames: {width}x{height}, {frame.dtype}, BGR", flush=True)
            result = 0
            application.quit()

    def on_error(message: str) -> None:
        print(message, file=sys.stderr, flush=True)
        application.quit()

    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(lambda: on_error("Timed out waiting for camera frames."))
    controller.frame_ready.connect(on_frame)
    controller.camera_error.connect(on_error)
    # Start after entering the event loop, including synchronous error paths.
    QTimer.singleShot(0, lambda: controller.start(matches[0].device_id))
    timeout.start(15_000)
    try:
        application.exec()
    finally:
        controller.stop()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
