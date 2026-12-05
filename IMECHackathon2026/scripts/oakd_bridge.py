#!/usr/bin/env python3
"""Stream an OAK-D (Lite) RGB camera into a v4l2loopback device as a webcam.

The OAK-D is a DepthAI device, not a UVC webcam, so OpenCV/LeLab cannot open it
directly. This reads its colour preview with DepthAI and pipes raw frames through
ffmpeg into a v4l2loopback node (e.g. /dev/video9), which LeLab then lists like
any other camera.

The loopback device must already exist (launch.sh loads v4l2loopback with sudo).
Prints ``OAKD_BRIDGE_READY`` once the first frame has been written.
"""

import argparse
import signal
import subprocess
import sys
import time

READY_MARKER = "OAKD_BRIDGE_READY"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--device", default="/dev/video9", help="v4l2loopback device to write to")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--pix-fmt", default="yuyv422", help="pixel format written to the device")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        import depthai as dai
    except ModuleNotFoundError:
        print(
            "depthai is not installed in this environment. Install it with:\n"
            f'  uv pip install --python {sys.executable} "depthai<3"',
            file=sys.stderr,
        )
        return 1
    if int(str(getattr(dai, "__version__", "2")).split(".")[0]) >= 3:
        print('This bridge uses the DepthAI v2 API; install "depthai<3".', file=sys.stderr)
        return 1

    if not dai.Device.getAllAvailableDevices():
        print("DepthAI found no OAK-D device. Check the USB cable and udev rule.", file=sys.stderr)
        return 1

    ffmpeg = subprocess.Popen(
        [
            "ffmpeg", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{args.width}x{args.height}", "-r", str(args.fps),
            "-i", "-",
            "-vcodec", "rawvideo", "-pix_fmt", args.pix_fmt,
            "-f", "v4l2", args.device,
        ],
        stdin=subprocess.PIPE,
    )

    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    pipeline = dai.Pipeline()
    camera = pipeline.createColorCamera()
    camera.setPreviewSize(args.width, args.height)
    camera.setInterleaved(False)
    camera.setFps(args.fps)
    output = pipeline.createXLinkOut()
    output.setStreamName("rgb")
    camera.preview.link(output.input)

    try:
        with dai.Device(pipeline) as device:
            queue = device.getOutputQueue("rgb", maxSize=4, blocking=False)
            announced = False
            while not stopping:
                packet = queue.tryGet()
                if packet is None:
                    if ffmpeg.poll() is not None:
                        raise RuntimeError("ffmpeg exited; is the loopback device writable?")
                    time.sleep(0.005)
                    continue
                ffmpeg.stdin.write(packet.getCvFrame().tobytes())
                if not announced:
                    print(f"{READY_MARKER} streaming OAK-D to {args.device}", flush=True)
                    announced = True
    except BrokenPipeError:
        print("ffmpeg closed its input; stopping the OAK-D bridge.", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(f"OAK-D bridge failed: {error}", file=sys.stderr)
        return 1
    finally:
        if ffmpeg.stdin:
            try:
                ffmpeg.stdin.close()
            except BrokenPipeError:
                pass
        try:
            ffmpeg.wait(timeout=3)
        except subprocess.TimeoutExpired:
            ffmpeg.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
