# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Tests for lelab.calibrate — manager initial state and request schema."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize(
    "pos,expected",
    [
        (-5, False),  # negative — bad frame
        (0, False),  # lower bound is exclusive (old check: pos > 0)
        (1, True),
        (100, True),
        (2000, True),
        (4095, True),  # encoder max
        (4999, True),
        (5000, False),  # upper bound is exclusive (old check: pos < 5000)
        (6000, False),  # extreme — bad frame
    ],
)
def test_is_valid_position_boundaries(pos, expected) -> None:
    """Pins the plausible-encoder-range filter that replaced three duplicated
    inline `pos > 0 and pos < 5000` checks. Boundaries are exclusive on both ends."""
    from lelab.calibrate import _is_valid_position

    assert _is_valid_position(pos) is expected


def test_calibration_status_defaults_to_idle() -> None:
    from lelab.calibrate import CalibrationStatus

    status = CalibrationStatus()
    assert status.calibration_active is False
    assert status.status == "idle"
    assert status.device_type is None
    assert status.error is None
    assert status.step == 0


def test_calibration_request_dataclass_round_trip() -> None:
    from lelab.calibrate import CalibrationRequest

    req = CalibrationRequest(
        device_type="teleop",
        port="/dev/ttyUSB0",
        config_file="my_calib",
    )
    assert req.device_type == "teleop"
    assert req.port == "/dev/ttyUSB0"
    assert req.config_file == "my_calib"
    assert req.robot_name is None


def test_calibration_manager_starts_idle() -> None:
    from lelab.calibrate import CalibrationManager

    mgr = CalibrationManager()
    assert mgr.status.calibration_active is False
    assert mgr.status.status == "idle"
    assert mgr.device is None
    assert mgr.calibration_thread is None


def test_calibration_manager_get_status_when_idle_returns_status_object() -> None:
    from lelab.calibrate import CalibrationManager, CalibrationStatus

    mgr = CalibrationManager()
    s = mgr.get_status()
    assert isinstance(s, CalibrationStatus)
    assert s.status == "idle"


def test_calibration_manager_rejects_double_start_via_message() -> None:
    """When calibration_active is True, start_calibration returns success=False."""
    from lelab.calibrate import CalibrationManager, CalibrationRequest

    mgr = CalibrationManager()
    mgr.status.calibration_active = True  # simulate already running

    result = mgr.start_calibration(
        CalibrationRequest(device_type="teleop", port="/dev/null", config_file="x")
    )
    assert result.get("success") is False
    assert "already" in result.get("message", "").lower()


def test_mecharm_calibration_requires_explicit_safety_confirmation() -> None:
    from lelab.calibrate import CalibrationManager, CalibrationRequest

    manager = CalibrationManager()
    result = manager.start_calibration(
        CalibrationRequest(
            device_type="robot",
            port="/dev/null",
            config_file="arm",
            robot_model="mecharm270",
            calibration_mode="zero_servos",
        )
    )

    assert result["success"] is False
    assert "confirm" in result["message"].lower()


def test_cleanup_device_force_releases_and_clears_when_disconnect_fails() -> None:
    """A failed device.disconnect() must still force-close the port and clear the
    device handle — otherwise the COM port stays busy and blocks the next run."""
    from lelab.calibrate import CalibrationManager

    class PortHandler:
        def __init__(self) -> None:
            self.closed = False

        def closePort(self) -> None:  # noqa: N802 - mirrors LeRobot port handler API
            self.closed = True

    class Device:
        def __init__(self) -> None:
            self.bus = type("Bus", (), {"port_handler": PortHandler()})()

        def disconnect(self) -> None:
            raise RuntimeError("Failed to write 'Torque_Enable' on id_=6")

    mgr = CalibrationManager()
    device = Device()
    mgr.device = device

    mgr._cleanup_device()

    assert device.bus.port_handler.closed is True  # force-released despite failure
    assert mgr.device is None  # handle cleared so a new calibration can start


class FakeMechArmController:
    def __init__(self) -> None:
        self.angles = [10.0, -5.0, 3.0, 2.0, -1.0, 4.0]
        self.commands: list[object] = []
        self.closed = False

    def is_power_on(self) -> int:
        return 1

    def get_angles(self) -> list[float]:
        return self.angles

    def release_all_servos(self) -> None:
        self.commands.append("release")

    def set_servo_calibration(self, servo_id: int) -> None:
        self.commands.append(("zero", servo_id))
        if servo_id == 6:
            self.angles = [0.0] * 6

    def focus_all_servos(self) -> None:
        self.commands.append("focus")

    def close(self) -> None:
        self.closed = True


def test_mecharm_factory_verification_persists_without_writing_zero_points(
    monkeypatch,
) -> None:
    from lelab import calibrate
    from lelab.utils import config as config_utils

    controller = FakeMechArmController()
    writes = []
    monkeypatch.setitem(
        sys.modules,
        "pymycobot",
        SimpleNamespace(MechArm270=lambda *_args: controller),
    )
    monkeypatch.setattr(
        config_utils,
        "save_robot_record",
        lambda name, data, allow_create: writes.append((name, data, allow_create)),
    )
    manager = calibrate.CalibrationManager()
    request = calibrate.CalibrationRequest(
        device_type="robot",
        port="/dev/fake",
        config_file="arm",
        robot_name="arm",
        robot_model="mecharm270",
        calibration_mode="verify",
        safety_confirmed=True,
    )

    manager._run_mecharm_calibration(request)
    manager._cleanup_device()

    assert not any(isinstance(command, tuple) for command in controller.commands)
    assert writes == [
        (
            "arm",
            {
                "robot_type": "mecharm270",
                "follower_port": "/dev/fake",
                "follower_config": "mecharm270",
                "calibration_verified": True,
            },
            False,
        )
    ]
    assert controller.closed is True


def test_mecharm_zero_calibration_writes_all_six_servos(monkeypatch) -> None:
    from lelab import calibrate
    from lelab.utils import config as config_utils

    controller = FakeMechArmController()
    monkeypatch.setitem(
        sys.modules,
        "pymycobot",
        SimpleNamespace(MechArm270=lambda *_args: controller),
    )
    monkeypatch.setattr(config_utils, "save_robot_record", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(calibrate.time, "sleep", lambda _seconds: None)
    manager = calibrate.CalibrationManager()
    manager._step_complete.set()
    request = calibrate.CalibrationRequest(
        device_type="robot",
        port="/dev/fake",
        config_file="arm",
        robot_model="mecharm270",
        calibration_mode="zero_servos",
        safety_confirmed=True,
    )

    manager._run_mecharm_calibration(request)
    manager._cleanup_device()

    assert controller.commands == [
        "release",
        ("zero", 1),
        ("zero", 2),
        ("zero", 3),
        ("zero", 4),
        ("zero", 5),
        ("zero", 6),
        "focus",
    ]
    assert controller.closed is True
