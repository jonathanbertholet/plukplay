"""Capture one idle USB webcam frame in an isolated, short-lived process.

Only the authenticated MCP route invokes this helper. Active recordings and
rollouts use their existing frame buffers instead of opening the camera again.
JPEG bytes go to stdout; diagnostics go to stderr.
"""

import argparse
import platform
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    args = parser.parse_args()
    import cv2

    backend = {
        "Darwin": cv2.CAP_AVFOUNDATION,
        "Windows": cv2.CAP_DSHOW,
        "Linux": cv2.CAP_V4L2,
    }.get(platform.system(), cv2.CAP_ANY)
    capture = cv2.VideoCapture(args.index, backend)
    try:
        if not capture.isOpened():
            raise RuntimeError("Camera could not open; check camera permissions and device availability")
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        for _ in range(10):
            ok, frame = capture.read()
            if not ok or frame is None:
                continue
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                raise RuntimeError("Could not encode the camera frame")
            sys.stdout.buffer.write(encoded.tobytes())
            return
        raise RuntimeError("Camera opened but did not deliver a frame")
    finally:
        capture.release()


if __name__ == "__main__":
    main()
