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
"""Tests for lelab.teleoperate — request schema and status handlers."""

from __future__ import annotations

import queue
import threading
import time

import pytest


def test_teleoperate_request_rejects_missing_fields() -> None:
    from pydantic import ValidationError

    from lelab.teleoperate import TeleoperateRequest

    with pytest.raises(ValidationError):
        TeleoperateRequest()


def test_handle_teleoperation_status_returns_dict() -> None:
    from lelab.teleoperate import handle_teleoperation_status

    result = handle_teleoperation_status()
    assert isinstance(result, dict)


def test_handle_get_joint_positions_returns_dict_when_idle() -> None:
    from lelab.teleoperate import handle_get_joint_positions

    result = handle_get_joint_positions()
    assert isinstance(result, dict)


def test_get_joint_positions_from_robot_uses_provided_object() -> None:
    from lelab.teleoperate import get_joint_positions_from_robot
    from tests.mocks import FakeRobot

    robot = FakeRobot()
    robot.connect()
    positions = get_joint_positions_from_robot(robot)
    assert isinstance(positions, dict)


def test_get_joint_positions_maps_degrees_to_radians_without_correction() -> None:
    """Every joint maps its Present_Position (degrees around the calibration
    center) straight to radians, deg * pi/180, with no per-joint offset.
    shoulder_lift/elbow_flex used to be run through a correction table; a
    calibration that would have triggered it is supplied here to prove the
    offset is gone and they now map like every other joint."""
    import math

    from lelab.teleoperate import get_joint_positions_from_robot

    class _Cal:
        # The removed correction derived its offset from range_min/range_max.
        range_min = 0
        range_max = 4095

    class _Robot:
        calibration = {"shoulder_lift": _Cal(), "elbow_flex": _Cal()}

        def get_observation(self):
            return {
                "shoulder_pan.pos": 0.0,
                "shoulder_lift.pos": 90.0,
                "elbow_flex.pos": -45.0,
                "wrist_flex.pos": 30.0,
                "wrist_roll.pos": 12.0,
                "gripper.pos": 50.0,
            }

    positions = get_joint_positions_from_robot(_Robot())

    assert positions["Rotation"] == pytest.approx(0.0)
    assert positions["Pitch"] == pytest.approx(math.radians(90.0))
    assert positions["Elbow"] == pytest.approx(math.radians(-45.0))
    assert positions["Wrist_Pitch"] == pytest.approx(math.radians(30.0))
    assert positions["Wrist_Roll"] == pytest.approx(math.radians(12.0))
    assert positions["Jaw"] == pytest.approx(math.radians(50.0))


def test_start_teleoperation_reports_connection_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device that fails to connect must make the start handler return
    success=False (so the UI surfaces the error and doesn't navigate to an
    empty teleop screen) and reset state so a retry isn't blocked. Previously
    the connect ran in a worker thread and the handler always claimed success.
    """
    import lelab.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "setup_calibration_files", lambda leader, follower: ("leader", "follower"))

    class _Bus:
        def connect(self) -> None:
            raise RuntimeError("serial port unavailable")

    class _Device:
        def __init__(self, config) -> None:
            self.bus = _Bus()
            self.cameras: dict = {}
            self.disconnected = False

        def disconnect(self) -> None:
            self.disconnected = True

    monkeypatch.setattr(teleop, "SO101Follower", _Device)
    monkeypatch.setattr(teleop, "SO101Leader", _Device)

    request = teleop.TeleoperateRequest(
        leader_port="COM_LEADER",
        follower_port="COM_FOLLOWER",
        leader_config="leader",
        follower_config="follower",
    )
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is False
    # The message must name the arm that failed (the follower connects first).
    assert "follower" in result["message"].lower()
    assert "COM_FOLLOWER" in result["message"]
    # State must be reset so the next attempt isn't blocked by the mutex.
    assert teleop.teleoperation_active is False


def test_start_teleoperation_disconnects_follower_when_leader_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The partial-connect path: if the follower connects but the leader then
    fails, the follower must be disconnected so its serial port is released.
    """
    import lelab.teleoperate as teleop

    monkeypatch.setattr(teleop, "teleoperation_active", False)
    monkeypatch.setattr(teleop, "setup_calibration_files", lambda leader, follower: ("leader", "follower"))

    class _OkBus:
        def connect(self) -> None:
            pass

    class _FailingBus:
        def connect(self) -> None:
            raise RuntimeError("leader offline")

    class _Follower:
        def __init__(self, config) -> None:
            self.bus = _OkBus()
            self.cameras: dict = {}
            self.disconnected = False

        def disconnect(self) -> None:
            self.disconnected = True

    class _Leader:
        def __init__(self, config) -> None:
            self.bus = _FailingBus()
            self.disconnected = False

        def disconnect(self) -> None:
            self.disconnected = True

    created: dict = {}
    monkeypatch.setattr(
        teleop, "SO101Follower", lambda config: created.setdefault("follower", _Follower(config))
    )
    monkeypatch.setattr(teleop, "SO101Leader", lambda config: created.setdefault("leader", _Leader(config)))

    request = teleop.TeleoperateRequest(
        leader_port="COM_LEADER",
        follower_port="COM_FOLLOWER",
        leader_config="leader",
        follower_config="follower",
    )
    result = teleop.handle_start_teleoperation(request)

    assert result["success"] is False
    assert "leader" in result["message"].lower()
    # The already-connected follower must have been cleaned up.
    assert created["follower"].disconnected is True
    assert teleop.teleoperation_active is False


@pytest.fixture
def mecharm_session(monkeypatch):
    import lerobot_robot_mecharm

    from lelab import record, rollout, teleoperate
    from lelab.calibrate import calibration_manager

    class Robot:
        def __init__(self):
            self.is_connected = False
            self.pump_commanded = False
            self.servos_released = False
            self.commands = []
            self.executed = threading.Event()
            self.closed = threading.Event()

        def connect(self):
            self.is_connected = True

        def configure(self):
            pass

        def get_observation(self):
            return {**dict.fromkeys((f"joint{i}.pos" for i in range(1, 7)), 0.0), "pump": 0.0}

        def move_joint(self, joint_id, direction):
            self.commands.append((joint_id, direction))
            self.executed.set()

        def move_cartesian(self, axis, direction):
            self.commands.append(("xyz", axis, direction))
            self.executed.set()

        def move_orientation(self, axis, direction):
            self.commands.append(("rot", axis, direction))
            self.executed.set()

        def change_step_scale(self, direction):
            self.commands.append(("scale", direction))
            self.executed.set()

        def release_servos(self):
            self.servos_released = True
            self.commands.append("release")
            self.executed.set()

        def focus_servos(self):
            self.servos_released = False
            self.commands.append("focus")
            self.executed.set()

        def set_pump(self, enabled):
            self.pump_commanded = enabled
            self.commands.append(("pump", enabled))

        def stop(self):
            self.commands.append("stop")

        def disconnect(self):
            self.is_connected = False
            self.commands.append("disconnect")
            self.closed.set()

    robot = Robot()
    monkeypatch.setattr(lerobot_robot_mecharm, "MechArm270", lambda _config: robot)
    monkeypatch.setattr(record, "recording_active", False)
    monkeypatch.setattr(rollout, "inference_active", False)
    monkeypatch.setattr(calibration_manager.status, "calibration_active", False)
    for name, value in (
        ("teleoperation_active", False),
        ("teleoperation_thread", None),
        ("current_robot", None),
        ("mecharm_control_token", None),
        ("mecharm_commands", queue.Queue(maxsize=teleoperate.MECHARM_QUEUE_SIZE)),
        ("mecharm_error", None),
        ("mecharm_command_error", None),
        ("mecharm_observation", {}),
        ("mecharm_heartbeat", 0.0),
        ("active_robot_type", "so101"),
        ("_stop_requested", threading.Event()),
    ):
        monkeypatch.setattr(teleoperate, name, value)
    request = {
        "leader_port": "",
        "follower_port": "/fake",
        "leader_config": "",
        "follower_config": "",
        "robot_type": "mecharm270",
        "calibration_verified": True,
        "interlock_confirmed": True,
    }
    yield teleoperate, robot, request
    if teleoperate.teleoperation_active:
        teleoperate.handle_stop_teleoperation()
    if teleoperate.teleoperation_thread is not None:
        teleoperate.teleoperation_thread.join(timeout=3)


def test_mecharm_standalone_api_executes_joint_command_and_cleans_up(mecharm_session):
    from fastapi.testclient import TestClient

    from lelab.server import app

    teleop, robot, request = mecharm_session
    client = TestClient(app, base_url="http://localhost:8000")
    headers = {"origin": "http://localhost:8000"}
    assert client.post("/move-arm", json=request).status_code == 403
    result = client.post("/move-arm", json=request, headers=headers).json()
    assert result["success"]
    headers["x-mecharm-token"] = result["control_token"]
    response = client.post(
        "/mecharm-teleop-command", headers=headers,
        json={"key": "joint2-", "sent_at": time.time()},
    )
    assert response.status_code == 200
    assert robot.executed.wait(timeout=2)
    assert (2, -1) in robot.commands
    assert client.post("/mecharm-teleop-heartbeat", headers=headers).status_code == 200
    assert client.post("/stop-teleoperation").status_code == 403
    result = client.post("/stop-teleoperation", headers=headers).json()
    assert result["success"]
    assert robot.commands[-3:] == ["stop", ("pump", False), "disconnect"]
    assert teleop.teleoperation_active is False
    assert teleop.mecharm_control_token is None


def test_mecharm_standalone_rejects_missing_confirmation_and_busy_recording(mecharm_session, monkeypatch):
    from lelab import record

    teleop, robot, request = mecharm_session
    result = teleop.handle_start_teleoperation(
        teleop.TeleoperateRequest(**{**request, "interlock_confirmed": False})
    )
    assert result["success"] is False
    assert not robot.is_connected
    monkeypatch.setattr(record, "recording_active", True)
    result = teleop.handle_start_teleoperation(teleop.TeleoperateRequest(**request))
    assert result["success"] is False
    assert "Recording" in result["message"]
    assert not robot.is_connected


def test_mecharm_standalone_watchdog_stops_and_releases_robot(mecharm_session, monkeypatch):
    teleop, robot, _request = mecharm_session
    robot.connect()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "current_robot", robot)
    monkeypatch.setattr(teleop, "mecharm_control_token", "secret")
    monkeypatch.setattr(teleop, "mecharm_heartbeat", time.monotonic() - 4)
    teleop._mecharm_worker(robot)
    assert "heartbeat lost" in teleop.mecharm_error
    assert robot.commands == ["stop", ("pump", False), "disconnect"]
    assert teleop.current_robot is None
    assert not teleop.teleoperation_active


def test_mecharm_standalone_failure_still_turns_off_pump_and_disconnects(mecharm_session, monkeypatch):
    teleop, robot, _request = mecharm_session
    robot.connect()
    monkeypatch.setattr(teleop, "teleoperation_active", True)
    monkeypatch.setattr(teleop, "mecharm_control_token", "secret")
    monkeypatch.setattr(teleop, "mecharm_heartbeat", time.monotonic())
    teleop.mecharm_commands.put_nowait((time.time(), "joint1+"))

    def fail_move(*_args):
        raise RuntimeError("joint command failed")

    def fail_stop():
        raise RuntimeError("stop readback failed")

    monkeypatch.setattr(robot, "move_joint", fail_move)
    monkeypatch.setattr(robot, "stop", fail_stop)
    teleop._mecharm_worker(robot)
    assert "joint command failed" in teleop.mecharm_error
    assert "stop readback failed" in teleop.mecharm_error
    assert robot.commands == [("pump", False), "disconnect"]
    assert not teleop.teleoperation_active


def test_mecharm_standalone_commands_require_token_and_fresh_timestamp(mecharm_session):
    from fastapi.testclient import TestClient

    from lelab.server import app

    _teleop, _robot, request = mecharm_session
    client = TestClient(app, base_url="http://localhost:8000")
    headers = {"origin": "http://localhost:8000"}
    result = client.post("/move-arm", json=request, headers=headers).json()
    command = {"key": "joint1+", "sent_at": time.time()}
    assert client.post("/mecharm-teleop-command", json=command, headers=headers).status_code == 403
    headers["x-mecharm-token"] = result["control_token"]
    command["sent_at"] = time.time() - 2
    assert client.post("/mecharm-teleop-command", json=command, headers=headers).status_code == 409


@pytest.mark.parametrize(
    "key,expected",
    [("w", ("xyz", 0, 1)), ("d", ("xyz", 1, -1)), ("e", ("xyz", 2, -1)),
     ("ry-", ("rot", 1, -1)), ("rz+", ("rot", 2, 1)),
     ("release", "release"), ("focus", "focus"),
     ("faster", ("scale", 1)), ("slower", ("scale", -1))],
)
def test_mecharm_standalone_cartesian_and_servo_commands(mecharm_session, key, expected):
    from fastapi.testclient import TestClient

    from lelab.server import app

    teleop, robot, request = mecharm_session
    client = TestClient(app, base_url="http://localhost:8000")
    headers = {"origin": "http://localhost:8000"}
    result = client.post("/move-arm", json=request, headers=headers).json()
    headers["x-mecharm-token"] = result["control_token"]
    response = client.post(
        "/mecharm-teleop-command", headers=headers, json={"key": key, "sent_at": time.time()},
    )
    assert response.status_code == 200
    assert robot.executed.wait(timeout=2)
    assert expected in robot.commands
    status = client.get("/teleoperation-status").json()
    assert status["servos_released"] is (key == "release")


def test_mecharm_repeated_clicks_all_execute(mecharm_session):
    from fastapi.testclient import TestClient

    from lelab.server import app

    teleop, robot, request = mecharm_session
    client = TestClient(app, base_url="http://localhost:8000")
    headers = {"origin": "http://localhost:8000"}
    headers["x-mecharm-token"] = client.post("/move-arm", json=request, headers=headers).json()["control_token"]
    for _ in range(5):
        response = client.post(
            "/mecharm-teleop-command", headers=headers,
            json={"key": "joint3+", "sent_at": time.time()},
        )
        assert response.status_code == 200
    deadline = time.monotonic() + 3
    while robot.commands.count((3, 1)) < 5 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert robot.commands.count((3, 1)) == 5


def test_mecharm_status_counts_executed_and_rejected_commands(mecharm_session, monkeypatch):
    from fastapi.testclient import TestClient

    from lelab.server import app

    teleop, robot, request = mecharm_session

    def move_cartesian(axis, direction):
        robot.executed.set()
        if direction < 0:
            raise ValueError("No inverse-kinematics solution for this step")
        robot.commands.append(("xyz", axis, direction))

    monkeypatch.setattr(robot, "move_cartesian", move_cartesian, raising=False)
    client = TestClient(app, base_url="http://localhost:8000")
    headers = {"origin": "http://localhost:8000"}
    headers["x-mecharm-token"] = client.post("/move-arm", json=request, headers=headers).json()["control_token"]
    for key in ("w", "w", "s"):
        assert client.post(
            "/mecharm-teleop-command", headers=headers, json={"key": key, "sent_at": time.time()}
        ).status_code == 200
    deadline = time.monotonic() + 3
    status = {}
    while time.monotonic() < deadline:
        status = client.get("/teleoperation-status").json()
        if status["commands_executed"] + status["commands_rejected"] >= 3:
            break
        time.sleep(0.02)
    assert (status["commands_executed"], status["commands_rejected"]) == (2, 1)
