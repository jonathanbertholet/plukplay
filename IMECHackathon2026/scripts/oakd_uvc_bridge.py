#!/usr/bin/env python3
"""Make an OAK-D (Lite) appear as a standard USB webcam using DepthAI's UVC mode.

Intended for macOS and Windows, where the Linux v4l2loopback bridge
(oakd_bridge.py) is not available; it also works on Linux. While this script
runs, the OAK-D's colour
camera enumerates as a USB Video Class webcam named "OAKD-Virtual", which LeLab
(and any other camera app) lists like a normal camera. No extra drivers or
virtual-camera software are needed.

    python scripts/oakd_uvc_bridge.py                 # 1280x720 (default)
    python scripts/oakd_uvc_bridge.py --resolution 480p   # 640x480, matches the Linux bridge
    python scripts/oakd_uvc_bridge.py --resolution 1080p

Keep it running while LeLab uses the camera; stop it with Ctrl+C. On macOS,
allow the USB accessory to connect if prompted. The first time, Windows may
take a few seconds to install the generic webcam driver.
"""

import argparse
import sys
import time

READY_MARKER = "OAKD_UVC_READY"
CAMERA_NAME = "OAKD-Virtual"

# name -> (output width, output height)
RESOLUTIONS = {
    "1080p": (1920, 1080),
    "720p": (1280, 720),
    "480p": (640, 480),
}


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--resolution", choices=sorted(RESOLUTIONS), default="720p",
        help="webcam resolution (480p = 640x480, center-cropped to 4:3)",
    )
    parser.add_argument("--fps", type=int, default=30, help="Requested RGB sensor rate (default: 30)")
    parser.add_argument("--name", default=CAMERA_NAME, help="webcam name shown by the OS")
    parser.add_argument(
        "--wait", action="store_true",
        help="wait for an OAK-D to be connected instead of exiting when none is found",
    )
    return parser.parse_args(argv)


def build_pipeline(dai, resolution: str, fps: int, name: str):
    """DepthAI pipeline: colour camera -> (optional 4:3 crop/resize) -> UVC output."""
    width, height = RESOLUTIONS[resolution]
    pipeline = dai.Pipeline()

    camera = pipeline.createColorCamera()
    camera.setBoardSocket(dai.CameraBoardSocket.CAM_A)
    camera.setResolution(dai.ColorCameraProperties.SensorResolution.THE_1080_P)
    camera.setInterleaved(False)
    camera.setFps(fps)

    uvc = pipeline.createUVC()
    if resolution == "1080p":
        camera.setVideoSize(1920, 1080)
        camera.video.link(uvc.input)
    else:
        # Downscale the full 1080p field of view to 720p on the ISP.
        camera.setIspScale(2, 3)
        camera.setVideoSize(1280, 720)
        if resolution == "720p":
            camera.video.link(uvc.input)
        else:
            # 640x480: center-crop 720p to 4:3 (960x720), then resize. NV12 for UVC.
            manip = pipeline.createImageManip()
            manip.initialConfig.setCropRect(0.125, 0.0, 0.875, 1.0)
            manip.initialConfig.setResize(width, height)
            manip.initialConfig.setFrameType(dai.ImgFrame.Type.NV12)
            manip.setMaxOutputFrameSize(width * height * 3 // 2)
            camera.video.link(manip.inputImage)
            manip.out.link(uvc.input)

    board = dai.Device.Config().board
    board.uvc = dai.BoardConfig.UVC(width, height)
    board.uvc.frameType = dai.ImgFrame.Type.NV12
    board.uvc.cameraName = name
    pipeline.setBoardConfig(board)
    return pipeline


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        import depthai as dai
    except ModuleNotFoundError:
        print(
            "depthai is not installed in this environment. Install it with:\n"
            f'  uv pip install --python "{sys.executable}" "depthai<3"',
            file=sys.stderr,
        )
        return 1
    if int(str(getattr(dai, "__version__", "2")).split(".")[0]) >= 3:
        print('This bridge uses the DepthAI v2 API; install "depthai<3".', file=sys.stderr)
        return 1
    try:
        devices = dai.Device.getAllAvailableDevices()
        if not devices and args.wait:
            print(
                "Waiting for an OAK-D on USB. Connect it with a USB3 data cable and "
                "allow the accessory if macOS asks. Ctrl+C to stop.",
                flush=True,
            )
            while not devices:
                time.sleep(1)
                devices = dai.Device.getAllAvailableDevices()
        if not devices:
            print(
                "DepthAI found no OAK-D. Check the USB cable (use a USB3 port) and that no "
                "other program (e.g. another bridge) is using the camera. "
                "Use --wait to wait for it to be connected.",
                file=sys.stderr,
            )
            return 1

        print("OAK-D detected; starting the USB webcam pipeline...", flush=True)
        pipeline = build_pipeline(dai, args.resolution, args.fps, args.name)
        width, height = RESOLUTIONS[args.resolution]
        with dai.Device(pipeline) as device:
            for sensor in device.getConnectedCameraFeatures():
                if sensor.socket == dai.CameraBoardSocket.CAM_A:
                    rates = [mode.maxFps for mode in sensor.configs
                             if (mode.width, mode.height) == (1920, 1080) and mode.maxFps > 0]
                    print(f"RGB sensor on CAM_A: {sensor.sensorName}", flush=True)
                    if rates and args.fps > max(rates):
                        raise RuntimeError(f"{sensor.sensorName} reports a {max(rates):g} fps maximum "
                                           f"in the 1080p source mode; the bridge was asked for {args.fps} fps")
            print(
                f"{READY_MARKER} OAK-D is now a USB webcam named \"{args.name}\" "
                f"({width}x{height}, RGB sensor requested at {args.fps} fps). "
                "Keep this window open; Ctrl+C to stop.",
                flush=True,
            )
            while not device.isClosed():
                time.sleep(0.5)
            print("The OAK-D disconnected.", file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        print("Stopping the OAK-D webcam.")
        return 0
    except RuntimeError as error:
        print(f"OAK-D UVC bridge failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
