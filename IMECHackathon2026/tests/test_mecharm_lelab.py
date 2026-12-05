"""MechArm recording integration tests without hardware."""

import queue
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lerobot_robot_mecharm.mecharm270 import JOINT_KEYS

from lelab import record, server


@pytest.fixture
def recording_request():
    return record.RecordingRequest(
        leader_port="",
        follower_port="/fake",
        leader_config="",
        follower_config="",
        dataset_repo_id="local/test",
        single_task="pick",
        robot_type="mecharm270",
        calibration_verified=True,
        interlock_confirmed=True,
    )


def test_mecharm_config_requires_confirmations(recording_request):
    recording_request.interlock_confirmed = False
    with pytest.raises(ValueError, match="interlocked"):
        record.create_record_config(recording_request)
    recording_request.interlock_confirmed = True
    config = record.create_record_config(recording_request)
    assert config.robot.pump_enabled
    assert config.robot.allow_experimental_motion


def test_control_endpoint_requires_origin_and_token(monkeypatch, recording_request):
    monkeypatch.setattr(record, "recording_active", True)
    monkeypatch.setattr(record, "recording_config", recording_request)
    monkeypatch.setattr(record, "current_robot", object())
    monkeypatch.setattr(record, "current_phase", "recording")
    monkeypatch.setattr(record, "recording_events", {"stop_recording": False})
    monkeypatch.setattr(record, "_mecharm_control_token", "secret")
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=1))
    client = TestClient(server.app, base_url="http://localhost:8000")
    command = {"key": "joint3+", "sent_at": time.time()}
    assert client.post("/mecharm-command", json=command).status_code == 403
    assert (
        client.post(
            "/mecharm-command",
            headers={"origin": "http://evil.example", "x-mecharm-token": "secret"},
            json=command,
        ).status_code
        == 403
    )
    headers = {"origin": "http://localhost:8000", "x-mecharm-token": "secret"}
    assert (
        client.post("/mecharm-command", headers=headers, json=command).status_code
        == 200
    )
    assert (
        client.post("/mecharm-command", headers=headers, json=command).status_code
        == 409
    )
    record._mecharm_commands.get_nowait()
    assert (
        client.post(
            "/mecharm-command",
            headers=headers,
            json={"key": "w", "sent_at": time.time() - 2},
        ).status_code
        == 409
    )


@pytest.mark.parametrize("key", ["joint0+", "joint7-", "joint1", "joint1++", "other"])
def test_control_endpoint_rejects_invalid_joint_commands(key):
    client = TestClient(server.app, base_url="http://localhost:8000")
    response = client.post(
        "/mecharm-command",
        headers={"origin": "http://localhost:8000", "x-mecharm-token": "secret"},
        json={"key": key, "sent_at": time.time()},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("key,joint_id,direction", [("joint1+", 1, 1), ("joint6-", 6, -1)])
def test_joint_command_reaches_adapter_and_records_sent_target(
    monkeypatch, tmp_path, recording_request, key, joint_id, direction
):
    from lerobot_robot_mecharm import MechArm270Config

    from lerobot.robots import make_robot_from_config

    sent = []
    controller = SimpleNamespace(
        is_power_on=lambda: 1,
        get_angles=lambda: [0.0] * 6,
        is_moving=lambda: 0,
        send_angles=lambda angles, speed: sent.append((angles, speed)) or 1,
        stop=lambda: None,
        close=lambda: None,
    )
    monkeypatch.setitem(
        sys.modules, "pymycobot", SimpleNamespace(MechArm270=lambda *_args: controller)
    )
    config = MechArm270Config(
        port="/fake",
        id="joint-control-test",
        calibration_dir=tmp_path,
        calibration_verified=True,
        allow_experimental_motion=True,
    )
    robot = make_robot_from_config(config)
    robot.connect()
    events = {"exit_early": False, "stop_recording": False}
    monkeypatch.setattr(record, "recording_active", True)
    monkeypatch.setattr(record, "recording_config", recording_request)
    monkeypatch.setattr(record, "current_robot", robot)
    monkeypatch.setattr(record, "current_phase", "recording")
    monkeypatch.setattr(record, "recording_events", events)
    monkeypatch.setattr(record, "_mecharm_control_token", "secret")
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=1))
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    monkeypatch.setattr(record, "_mecharm_control_error", None)
    client = TestClient(server.app, base_url="http://localhost:8000")
    response = client.post(
        "/mecharm-command",
        headers={"origin": "http://localhost:8000", "x-mecharm-token": "secret"},
        json={"key": key, "sent_at": time.time()},
    )
    assert response.status_code == 200
    frames = []

    def add_frame(frame):
        frames.append(frame)
        events["exit_early"] = True

    features = {
        "observation.state": {"dtype": "float32", "shape": (6,), "names": list(JOINT_KEYS)},
        "action": {"dtype": "float32", "shape": (6,), "names": list(JOINT_KEYS)},
    }
    try:
        record.mecharm_record_loop(
            robot=robot,
            events=events,
            fps=30,
            control_time_s=1,
            single_task="pick",
            dataset=SimpleNamespace(features=features, add_frame=add_frame),
        )
    finally:
        robot.disconnect()
    expected = np.zeros(6)
    expected[joint_id - 1] = direction
    np.testing.assert_array_equal(sent[0][0], expected)
    np.testing.assert_array_equal(frames[0]["action"], expected)
    np.testing.assert_array_equal(frames[0]["observation.state"], np.zeros(6))
    assert record._mecharm_control_error is None
    assert record._mecharm_commands.empty()


def test_record_loop_writes_sent_target_and_observation(monkeypatch):
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=1))
    record._mecharm_commands.put((time.time(), "w"))
    events = {"exit_early": False, "stop_recording": False}
    keys = [*JOINT_KEYS, "pump"]
    features = {
        "observation.state": {"dtype": "float32", "shape": (7,), "names": keys},
        "action": {"dtype": "float32", "shape": (7,), "names": keys},
    }

    class Robot:
        action_features = dict.fromkeys(keys, float)

        def get_observation(self):
            return dict.fromkeys(keys, 0.0)

        def move_cartesian(self, axis, direction):
            # WASD in recording is base-frame, the same as teleoperation.
            assert (axis, direction) == (0, 1)
            return {**dict.fromkeys(keys, 0.0), JOINT_KEYS[0]: 1.25}

    frames = []

    def add_frame(frame):
        frames.append(frame)
        events["exit_early"] = True

    dataset = SimpleNamespace(features=features, add_frame=add_frame)
    record.mecharm_record_loop(
        robot=Robot(),
        events=events,
        fps=30,
        control_time_s=1,
        single_task="pick",
        dataset=dataset,
    )
    np.testing.assert_array_equal(frames[0]["observation.state"], np.zeros(7))
    assert frames[0]["action"][0] == 1.25
    assert frames[0]["task"] == "pick"
    assert record._mecharm_observation == dict.fromkeys(keys, 0.0)


@pytest.mark.parametrize(
    "key,expected", [("ry-", ("rot", 1, -1)), ("rz+", ("rot", 2, 1)), ("faster", ("scale", 1))]
)
def test_record_loop_supports_orientation_and_step_scale(monkeypatch, key, expected):
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=8))
    record._mecharm_commands.put((time.time(), key))
    events = {"exit_early": False, "stop_recording": False}
    keys = [*JOINT_KEYS, "pump"]
    calls = []

    class Robot:
        action_features = dict.fromkeys(keys, float)

        def get_observation(self):
            return dict.fromkeys(keys, 0.0)

        def move_orientation(self, axis, direction):
            calls.append(("rot", axis, direction))
            return dict.fromkeys(keys, 0.0)

        def change_step_scale(self, direction):
            calls.append(("scale", direction))
            return 2.0

    def add_frame(_frame):
        events["exit_early"] = True

    features = {
        "observation.state": {"dtype": "float32", "shape": (7,), "names": keys},
        "action": {"dtype": "float32", "shape": (7,), "names": keys},
    }
    record.mecharm_record_loop(
        robot=Robot(), events=events, fps=30, control_time_s=1, single_task="pick",
        dataset=SimpleNamespace(features=features, add_frame=add_frame),
    )
    assert calls == [expected]
    assert record._mecharm_control_error is None


def test_lost_heartbeat_stops_recording(monkeypatch):
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic() - 4)
    with pytest.raises(RuntimeError, match="heartbeat lost"):
        record.mecharm_record_loop(
            robot=object(),
            events={"exit_early": False, "stop_recording": False},
            fps=30,
            control_time_s=1,
            single_task="pick",
        )


def test_recording_failure_turns_pump_off_and_disconnects(
    monkeypatch, recording_request
):
    from lerobot import datasets, robots

    calls = []

    class Robot:
        name = "mecharm270"
        cameras = {}
        action_features = dict.fromkeys([*JOINT_KEYS, "pump"], float)
        observation_features = action_features
        _controller = None

        def connect(self):
            self._controller = object()
            calls.append("connect")

        def configure(self):
            calls.append("configure")

        def stop(self):
            calls.append("stop")

        def set_pump(self, enabled):
            calls.append(("pump", enabled))

        def disconnect(self):
            self._controller = None
            calls.append("disconnect")

    robot = Robot()
    dataset = SimpleNamespace(finalize=lambda: calls.append("finalize"))
    monkeypatch.setattr(robots, "make_robot_from_config", lambda _config: robot)
    monkeypatch.setattr(
        datasets.LeRobotDataset, "create", lambda *args, **kwargs: dataset
    )
    monkeypatch.setattr(
        record,
        "mecharm_record_loop",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("failure")),
    )
    with pytest.raises(RuntimeError, match="failure"):
        record.record_with_web_events(
            record.create_record_config(recording_request),
            {"exit_early": False, "stop_recording": False, "rerecord_episode": False},
        )
    assert calls == [
        "connect",
        "configure",
        "stop",
        ("pump", False),
        "finalize",
        "disconnect",
    ]


def test_recording_creates_real_dataset_without_hardware(
    monkeypatch, tmp_path, recording_request
):
    from lerobot import robots

    class Robot:
        name = "mecharm270"
        cameras = {}
        action_features = dict.fromkeys([*JOINT_KEYS, "pump"], float)
        observation_features = action_features
        _controller = None

        def connect(self):
            self._controller = object()

        def configure(self):
            pass

        def get_observation(self):
            return dict.fromkeys(self.observation_features, 0.0)

        def stop(self):
            pass

        def set_pump(self, enabled):
            assert not enabled

        def disconnect(self):
            self._controller = None

    monkeypatch.setattr(robots, "make_robot_from_config", lambda _config: Robot())
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=1))
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    recording_request.video = False
    recording_request.fps = 3
    recording_request.episode_time_s = 1
    recording_request.num_episodes = 1
    config = record.create_record_config(recording_request)
    config.dataset.root = tmp_path / "dataset"
    dataset = record.record_with_web_events(
        config,
        {"exit_early": False, "stop_recording": False, "rerecord_episode": False},
    )
    assert dataset.num_episodes == 1
    assert dataset.num_frames > 0
    assert (config.dataset.root / "meta" / "info.json").is_file()


class _HandGuidingRobot:
    """Minimal robot whose measured joints move as if guided by hand."""

    def __init__(self, keys):
        self.keys = keys
        self.action_features = dict.fromkeys(keys, float)
        self.servos_released = False
        self.pump_commanded = False
        self.calls = []
        self.tick = 0

    def get_observation(self):
        self.tick += 1
        return {**dict.fromkeys(self.keys, 0.0), JOINT_KEYS[1]: 10.0 * self.tick, "pump": 0.0}

    def release_servos(self):
        self.servos_released = True
        self.calls.append("release")

    def focus_servos(self):
        self.servos_released = False
        self.calls.append("focus")


def _run_loop(robot, keys, frames_wanted, commands=()):
    monkey_queue = queue.Queue(maxsize=8)
    for key in commands:
        monkey_queue.put((time.time(), key))
    record._mecharm_commands = monkey_queue
    events = {"exit_early": False, "stop_recording": False}
    frames = []

    def add_frame(frame):
        frames.append(frame)
        if len(frames) >= frames_wanted:
            events["exit_early"] = True

    features = {
        "observation.state": {"dtype": "float32", "shape": (7,), "names": keys},
        "action": {"dtype": "float32", "shape": (7,), "names": keys},
    }
    record.mecharm_record_loop(
        robot=robot, events=events, fps=200, control_time_s=2, single_task="pick",
        dataset=SimpleNamespace(features=features, add_frame=add_frame),
    )
    return frames


def test_hand_guiding_releases_servos_and_records_measured_joints(monkeypatch):
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    monkeypatch.setattr(record, "_mecharm_control_mode", "hand")
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=8))
    keys = [*JOINT_KEYS, "pump"]
    robot = _HandGuidingRobot(keys)
    frames = _run_loop(robot, keys, frames_wanted=3)
    assert robot.calls == ["release"]
    # Action of every frame equals that frame's measured state.
    for frame in frames:
        np.testing.assert_array_equal(frame["action"], frame["observation.state"])
    assert [frame["action"][1] for frame in frames] == [10.0, 20.0, 30.0]


def test_switching_back_to_teleop_enforces_servos(monkeypatch):
    monkeypatch.setattr(record, "_mecharm_heartbeat", time.monotonic())
    monkeypatch.setattr(record, "_mecharm_control_mode", "hand")
    monkeypatch.setattr(record, "_mecharm_commands", queue.Queue(maxsize=8))
    keys = [*JOINT_KEYS, "pump"]
    robot = _HandGuidingRobot(keys)
    robot.servos_released = True  # already hand guiding
    _run_loop(robot, keys, frames_wanted=2, commands=["mode-teleop"])
    assert record._mecharm_control_mode == "teleop"
    assert robot.calls == ["focus"]
    assert robot.servos_released is False


def test_teleoperation_rejects_recording_mode_commands():
    from lelab import teleoperate

    with pytest.raises(ValueError):
        teleoperate.enqueue_mecharm_command("mode-hand", time.time())
