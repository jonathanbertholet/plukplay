"""Publish inference camera observations without reopening camera devices."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PREVIEW_DIR_ENV = "LELAB_INFERENCE_PREVIEW_DIR"
PREVIEW_CAMERAS_ENV = "LELAB_INFERENCE_PREVIEW_CAMERAS"


def preview_filename(camera_key: str) -> str:
    digest = hashlib.sha256(camera_key.encode()).hexdigest()[:16]
    return f"{digest}.jpg"


class FramePublisher:
    def __init__(self, output_dir: Path, camera_keys: list[str], fps: float = 5.0) -> None:
        self.output_dir = output_dir
        self.camera_keys = camera_keys
        self.interval = 1.0 / fps
        self.last_publish = 0.0

    def publish(self, observation: dict[str, Any]) -> None:
        now = time.monotonic()
        if now - self.last_publish < self.interval:
            return
        self.last_publish = now

        import cv2
        import numpy as np

        for camera_key in self.camera_keys:
            frame = observation.get(camera_key)
            if frame is None:
                continue
            if hasattr(frame, "detach"):
                frame = frame.detach().cpu().numpy()
            frame = np.asarray(frame)
            if frame.ndim != 3 or frame.shape[-1] not in (3, 4):
                continue
            color_code = cv2.COLOR_RGBA2BGRA if frame.shape[-1] == 4 else cv2.COLOR_RGB2BGR
            bgr = cv2.cvtColor(frame, color_code)
            ok, encoded = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if not ok:
                continue
            destination = self.output_dir / preview_filename(camera_key)
            temporary = destination.with_suffix(".tmp")
            temporary.write_bytes(encoded.tobytes())
            os.replace(temporary, destination)


def install_preview_hook() -> None:
    output = os.environ.get(PREVIEW_DIR_ENV)
    raw_camera_keys = os.environ.get(PREVIEW_CAMERAS_ENV)
    if not output or not raw_camera_keys:
        return

    camera_keys = json.loads(raw_camera_keys)
    if not isinstance(camera_keys, list) or not all(isinstance(key, str) for key in camera_keys):
        raise ValueError(f"{PREVIEW_CAMERAS_ENV} must contain a JSON list of strings")

    output_dir = Path(output)
    output_dir.mkdir(parents=True, exist_ok=True)
    publisher = FramePublisher(output_dir, camera_keys)

    from lerobot.rollout.strategies.core import RolloutStrategy

    original = RolloutStrategy._process_observation_and_notify

    def process_and_publish(self, processors, observation):
        try:
            publisher.publish(observation)
        except Exception as exc:
            logger.warning("Could not publish inference preview frame: %s", exc)
        return original(self, processors, observation)

    RolloutStrategy._process_observation_and_notify = process_and_publish


def _checkpoint_overrides(checkpoint: Path) -> dict[str, dict[str, Any]]:
    config_path = checkpoint / "config.json"
    if not config_path.is_file():
        return {}

    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("type") not in ("act", "smolvla"):
        return {}

    overrides = {}
    # LeRobot 0.6 rejects these fields. The exported null values select no override.
    for field in ("dtype", "optimizer_fused"):
        if field in config and config[field] is None:
            del config[field]
            overrides[config_path.name] = config

    if config["type"] != "smolvla":
        return overrides

    tokenizer = checkpoint / "tokenizer"
    processor_path = checkpoint / "policy_preprocessor.json"
    if tokenizer.is_dir() and processor_path.is_file():
        processor = json.loads(processor_path.read_text(encoding="utf-8"))
        # LeRobot 0.6 passes this value directly to Transformers, which needs a
        # local path for the tokenizer bundled with this checkpoint.
        for step in processor.get("steps", []):
            if step.get("registry_name") != "tokenizer_processor":
                continue
            settings = step.get("config", {})
            if settings.get("tokenizer_name") == "tokenizer":
                settings["tokenizer_name"] = str(tokenizer.resolve())
                overrides[processor_path.name] = processor

    return overrides


def _link_checkpoint_file(source: str | Path, destination: str | Path) -> None:
    try:
        os.link(Path(source).resolve(), destination)
    except OSError:
        shutil.copy2(source, destination)


@contextmanager
def _prepare_rollout_checkpoint():
    flag = "--policy.path="
    for index, arg in enumerate(sys.argv[1:], start=1):
        if arg.startswith(flag):
            break
    else:
        yield
        return

    checkpoint = Path(arg.removeprefix(flag))
    overrides = _checkpoint_overrides(checkpoint)
    if not overrides:
        yield
        return

    # The preview directory is also removed by the server after a stopped rollout.
    with tempfile.TemporaryDirectory(prefix="checkpoint-", dir=os.environ.get(PREVIEW_DIR_ENV)) as directory:
        compatible = Path(directory)
        for source in checkpoint.iterdir():
            destination = compatible / source.name
            if source.name in overrides:
                destination.write_text(json.dumps(overrides[source.name]), encoding="utf-8")
            elif source.is_dir():
                shutil.copytree(source, destination, copy_function=_link_checkpoint_file)
            else:
                _link_checkpoint_file(source, destination)

        logger.info("Prepared LeRobot-compatible checkpoint from %s", checkpoint)
        sys.argv[index] = f"{flag}{compatible}"
        try:
            yield
        finally:
            sys.argv[index] = arg


def main() -> None:
    install_preview_hook()

    # Register the MechArm270 robot type even when lerobot_robot_mecharm is only
    # on PYTHONPATH (lerobot's plugin discovery only scans installed packages).
    try:
        import lerobot_robot_mecharm  # noqa: F401
    except ImportError:
        logger.debug("lerobot_robot_mecharm not available; MechArm rollout disabled")

    from lerobot.scripts.lerobot_rollout import main as rollout_main

    with _prepare_rollout_checkpoint():
        rollout_main()


if __name__ == "__main__":
    main()
