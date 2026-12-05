"""Mac camera capture with native rate readback."""

import logging
import math

import cv2

from lerobot.cameras.opencv import OpenCVCamera
from lerobot.utils.errors import DeviceNotConnectedError

logger = logging.getLogger(__name__)


class AVFoundationCamera(OpenCVCamera):
    """Keep explicit robot FPS metadata while capturing at the device's rate.

    LeRobot requires a configured FPS for robot cameras. AVFoundation UVC
    devices can report a different native rate and reject FPS changes.
    Recording uses the native mode. A policy can explicitly request 60 fps.
    """

    def __init__(self, config, *, negotiate_fps=False):
        super().__init__(config)
        self.negotiate_fps = negotiate_fps

    def _validate_fps(self) -> None:
        if self.videocapture is None:
            raise DeviceNotConnectedError(f"{self} videocapture is not initialized")

        actual_fps = self.videocapture.get(cv2.CAP_PROP_FPS)
        if self.negotiate_fps and self.config.fps == 60 and not math.isclose(actual_fps, 60., rel_tol=.01):
            try:
                self.videocapture.set(cv2.CAP_PROP_FPS, 60.)
            except cv2.error as error:
                logger.warning("%s rejected 60 fps: %s", self, error)
            actual_fps = self.videocapture.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(actual_fps) or actual_fps <= 0:
            raise RuntimeError(f"{self} reported an invalid native capture rate: {actual_fps}")

        logger.info(
            "%s uses native capture FPS %.3f; configured recording FPS is %s",
            self, actual_fps, self.config.fps,
        )
        self.fps = actual_fps
