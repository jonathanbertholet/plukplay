"""Tests for the MechArm LeRobot adapter without hardware."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from lerobot_robot_mecharm import MechArm270Config
from lerobot_robot_mecharm.mecharm270 import JOINT_KEYS

from lerobot.robots import make_robot_from_config


@pytest.mark.parametrize(("policy_control", "initial", "negotiated"), [
    (True, 30., 60.), (True, 30., 30.), (True, 60., 60.), (False, 30., 30.), (False, 60., 60.),
])
def test_mac_camera_reads_back_native_fps(policy_control, initial, negotiated):
    import cv2
    from lerobot_robot_mecharm.camera import AVFoundationCamera

    capture = Mock()
    capture.get.side_effect = [initial, negotiated]
    camera = SimpleNamespace(videocapture=capture, config=SimpleNamespace(fps=60), negotiate_fps=policy_control)
    AVFoundationCamera._validate_fps(camera)
    if policy_control and initial != 60:
        capture.set.assert_called_once_with(cv2.CAP_PROP_FPS, 60.)
    else:
        capture.set.assert_not_called()
    assert camera.fps == negotiated


class FakeController:
    def __init__(self):
        self.angles = [0.0] * 6
        self.commands = []
        self.moving = 0
        self.closed = False
        self.command_result = 1
        self.outputs = []
        self.ik_target = None

    def is_power_on(self):
        return 1

    def get_angles(self):
        return self.angles

    def send_angles(self, angles, speed):
        self.commands.append((angles, speed))
        return self.command_result

    def stop(self):
        self.commands.append("stop")

    def is_moving(self):
        return self.moving

    def set_basic_output(self, pin, state):
        self.outputs.append((pin, state))

    def get_coords(self):
        return [100.0, 0.0, 100.0, 0.0, 0.0, 90.0]

    def solve_inv_kinematics(self, coords, angles):
        self.ik_target = coords
        return [1.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    def release_all_servos(self):
        self.commands.append("release")

    def focus_all_servos(self):
        self.commands.append("focus")

    def close(self):
        self.closed = True


@pytest.fixture
def robot(tmp_path, monkeypatch):
    controller = FakeController()
    monkeypatch.setitem(
        sys.modules,
        "pymycobot",
        SimpleNamespace(MechArm270=lambda *args: controller),
    )
    config = MechArm270Config(
        port="/fake",
        id="test",
        calibration_dir=tmp_path,
        calibration_verified=True,
        allow_experimental_motion=True,
    )
    device = make_robot_from_config(config)
    device.connect()
    yield device, controller
    if device._controller is not None:
        device.disconnect()


def test_requires_verified_calibration(tmp_path):
    config = MechArm270Config(port="/fake", id="test", calibration_dir=tmp_path)
    device = make_robot_from_config(config)
    with pytest.raises(NotImplementedError, match="calibration is not implemented"):
        device.connect()


def test_joint_targets_are_bounded_and_invalid_targets_rejected(robot):
    device, controller = robot
    action = dict.fromkeys(JOINT_KEYS, 0.0)
    action["joint1.pos"] = 20.0
    sent = device.send_action(action)
    assert sent["joint1.pos"] == 2.0
    assert controller.commands == [([2.0, 0.0, 0.0, 0.0, 0.0, 0.0], 5)]

    action["joint2.pos"] = 91.0
    with pytest.raises(ValueError, match="joint2.pos"):
        device.send_action(action)
    assert len(controller.commands) == 1


def test_stop_prevents_further_actions(robot):
    device, controller = robot
    device.stop()
    with pytest.raises(RuntimeError, match="was stopped"):
        device.send_action(dict.fromkeys(JOINT_KEYS, 0.0))
    assert controller.commands == ["stop"]


def test_unconfirmed_stop_is_reported(robot):
    device, controller = robot
    controller.moving = -1
    with pytest.raises(RuntimeError, match="Could not verify"):
        device.stop()
    with pytest.raises(RuntimeError, match="was stopped"):
        device.send_action(dict.fromkeys(JOINT_KEYS, 0.0))


def test_unacknowledged_send_is_not_an_error(robot):
    device, controller = robot
    controller.command_result = -1
    assert device.move_joint(1, 1)["joint1.pos"] == 1.0
    assert not device._stopped


def test_steps_accumulate_from_setpoint_so_gravity_sag_does_not_creep(robot, monkeypatch):
    device, controller = robot

    def send_angles(angles, speed):
        controller.commands.append((list(angles), speed))
        # Loaded joint 2 settles 1 degree short; joint 1 sits in its deadband.
        controller.angles = [0.0, angles[1] - 1.0, *angles[2:]]
        return -1

    monkeypatch.setattr(controller, "send_angles", send_angles)
    for _ in range(3):
        device.move_joint(1, 1)
    assert [command[0] for command in controller.commands] == [
        [1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        [2.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        [3.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ]
    assert device.setpoint == [3.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    assert not device._stopped


def test_tracking_error_while_not_moving_latches_stop(robot):
    device, controller = robot
    device.move_joint(1, 1)
    controller.angles = [1.0, -5.0, 0.0, 0.0, 0.0, 0.0]
    controller.moving = 0
    with pytest.raises(RuntimeError, match="joint2.pos is 5.0° from its commanded position"):
        device.move_joint(1, 1)
    assert device._stopped
    assert controller.commands[-1] == "stop"


def test_tracking_lag_while_moving_drops_command_without_latching(robot):
    device, controller = robot
    for _ in range(5):
        device.move_joint(1, 1)
    controller.moving = 1
    with pytest.raises(ValueError, match="catching up"):
        device.move_joint(1, 1)
    assert not device._stopped
    assert device.setpoint[0] == 5.0


def test_invalid_readback_rejects_command(robot):
    device, controller = robot
    controller.angles = []
    with pytest.raises(RuntimeError, match="invalid joint readings"):
        device.move_joint(1, 1)
    assert controller.commands == []


def test_real_controller_send_is_written_once_without_waiting(robot, monkeypatch):
    """With a real pymycobot controller, SEND_ANGLES is one write and no read."""
    device, fake = robot
    monkeypatch.delitem(sys.modules, "pymycobot")
    from pymycobot import MechArm270 as Controller

    real = Controller.__new__(Controller)
    real.thread_lock = False
    real.calibration_parameters = lambda **_kwargs: None
    writes = []
    real._write = writes.append
    real._read = lambda *_a, **_k: pytest.fail("waited for a reply")
    real.get_angles = lambda: [0.0] * 6
    device._controller = real
    device._write_angles([1.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    assert len(writes) == 1
    assert writes[0][3] == 0x22  # SEND_ANGLES
    device._controller = fake


def test_experimental_motion_is_disabled_by_default(robot):
    device, controller = robot
    device.config.allow_experimental_motion = False
    with pytest.raises(RuntimeError, match="motion is disabled"):
        device.send_action(dict.fromkeys(JOINT_KEYS, 0.0))
    assert controller.commands == []


def test_pump_commands_are_recorded_as_commanded_state(robot):
    device, controller = robot
    device.config.pump_enabled = True
    device.set_pump(False)
    assert device.get_observation()["pump"] == 0.0
    sent = device.send_action({**dict.fromkeys(JOINT_KEYS, 0.0), "pump": 1.0})
    assert sent["pump"] == 1.0
    assert device.get_observation()["pump"] == 1.0
    # Off disables the motor, pulses the exhaust, then de-energizes both outputs.
    assert controller.outputs == [(5, 1), (2, 0), (5, 1), (2, 1), (2, 1), (5, 0)]
    assert controller.commands == []


@pytest.mark.parametrize("joint_id,direction", [(1, 1), (3, -1), (6, 1)])
def test_joint_step_moves_only_selected_joint_without_ik(robot, joint_id, direction):
    device, controller = robot
    result = device.move_joint(joint_id, direction)
    expected = [0.0] * 6
    expected[joint_id - 1] = float(direction)
    assert controller.commands == [(expected, device.config.speed)]
    assert result == dict(zip(JOINT_KEYS, expected, strict=True))
    assert controller.ik_target is None


def test_joint_step_preserves_pump_and_configured_step_limit(robot):
    device, controller = robot
    device.config.pump_enabled = True
    device.config.max_relative_target = 0.5
    device.set_pump(True)
    result = device.move_joint(2, 1)
    assert result["joint2.pos"] == 0.5
    assert result["pump"] == 1.0
    assert controller.outputs == [(2, 1), (5, 0)]


def test_joint_step_rejects_joint_limit_violation(robot):
    device, controller = robot
    controller.angles[0] = 160.0
    device._setpoint[0] = 160.0
    with pytest.raises(ValueError, match="joint1.pos"):
        device.move_joint(1, 1)
    assert controller.commands == []


def test_joint_step_cannot_bypass_stopped_state(robot):
    device, controller = robot
    device.stop()
    with pytest.raises(RuntimeError, match="was stopped"):
        device.move_joint(1, 1)
    assert controller.commands == ["stop"]


def test_default_speed_is_five():
    assert MechArm270Config(port="/fake").speed == 5


BENT_POSE = [0.0, -20.0, -30.0, 0.0, -40.0, 0.0]


def _flange(joints):
    from lerobot_robot_mecharm.kinematics import forward_kinematics

    return forward_kinematics(joints)


def test_kinematics_matches_measured_robot_pose():
    # Real MechArm270 reading: get_angles -> get_coords (mm, xyz Euler deg).
    from pymycobot.tool_coords import CvtEulerAngleToRotationMatrix

    pose = _flange([-14.5, -55.28, -92.81, 144.84, 63.45, 127.08])
    assert np.linalg.norm(pose[:3, 3] * 1000 - [-212.4, 89.5, 216.0]) < 15
    measured = np.array(CvtEulerAngleToRotationMatrix(np.radians([112.7, -4.71, -140.39])))
    assert pose[:3, 2] @ measured[:, 2] > 0.999


@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize("direction", [-1, 1])
def test_cartesian_step_moves_along_base_axis_without_firmware_ik(robot, axis, direction):
    device, controller = robot
    controller.angles = list(BENT_POSE)
    device._setpoint = list(BENT_POSE)
    result = device.move_cartesian(axis, direction)
    targets = [result[key] for key in JOINT_KEYS]
    assert max(abs(t - c) for t, c in zip(targets, BENT_POSE)) <= device.config.max_relative_target
    moved = (_flange(targets)[:3, 3] - _flange(BENT_POSE)[:3, 3]) * 1000
    assert moved[axis] * direction > 0.5
    assert np.linalg.norm(np.delete(moved, axis)) < 0.3
    assert _flange(targets)[:3, 2] @ _flange(BENT_POSE)[:3, 2] > 0.9999
    assert controller.ik_target is None


def test_tool_step_moves_along_flange_axis(robot):
    device, controller = robot
    controller.angles = list(BENT_POSE)
    device._setpoint = list(BENT_POSE)
    result = device.move_tool(2, 1)
    targets = [result[key] for key in JOINT_KEYS]
    start = _flange(BENT_POSE)
    moved = _flange(targets)[:3, 3] - start[:3, 3]
    assert moved @ start[:3, 2] > 0.0005
    assert np.linalg.norm(moved - (moved @ start[:3, 2]) * start[:3, 2]) < 0.0003


def test_cartesian_step_near_full_stretch_is_rejected_without_moving(robot):
    device, controller = robot
    controller.angles = [-14.5, -55.28, -92.81, 144.84, 63.45, 127.08]
    device._setpoint = list(controller.angles)
    with pytest.raises(ValueError, match="singularity"):
        device.move_cartesian(1, 1)
    assert controller.commands == []
    assert not device._stopped


def test_focus_resets_setpoint_to_measured_pose(robot):
    device, controller = robot
    device.release_servos()
    assert device.setpoint is None
    controller.angles = [10.0, -20.0, -30.0, 0.0, 0.0, 0.0]
    device.focus_servos()
    assert device.setpoint == [10.0, -20.0, -30.0, 0.0, 0.0, 0.0]
    assert device.move_joint(1, 1)["joint1.pos"] == 11.0


def test_release_blocks_motion_until_servos_are_enforced(robot):
    device, controller = robot
    device.release_servos()
    assert device.servos_released
    assert controller.commands == ["stop", "release"]
    for move in (lambda: device.move_joint(1, 1), lambda: device.move_cartesian(0, 1)):
        with pytest.raises(ValueError, match="Servos are released"):
            move()
    with pytest.raises(ValueError, match="Servos are released"):
        device.send_action(dict.fromkeys(JOINT_KEYS, 0.0))
    assert not device._stopped
    device.focus_servos()
    assert not device.servos_released
    assert device.move_joint(1, 1)["joint1.pos"] == 1.0
    assert controller.commands[-2] == "focus"


@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize("direction", [-1, 1])
def test_orientation_step_rotates_tool_about_base_axis_in_place(robot, axis, direction):
    from lerobot_robot_mecharm.kinematics import _axis_angle

    device, controller = robot
    controller.angles = list(BENT_POSE)
    device._setpoint = list(BENT_POSE)
    result = device.move_orientation(axis, direction)
    targets = [result[key] for key in JOINT_KEYS]
    assert max(abs(t - c) for t, c in zip(targets, BENT_POSE)) <= device.config.max_relative_target
    start, end = _flange(BENT_POSE), _flange(targets)
    assert np.linalg.norm(end[:3, 3] - start[:3, 3]) < 0.0003
    # Relative rotation is about the requested base axis, in the requested sense.
    relative = end[:3, :3] @ start[:3, :3].T
    rotation_vector = 0.5 * np.array([
        relative[2, 1] - relative[1, 2],
        relative[0, 2] - relative[2, 0],
        relative[1, 0] - relative[0, 1],
    ])
    assert rotation_vector[axis] * direction > np.radians(0.25)
    assert np.linalg.norm(np.delete(rotation_vector, axis)) < np.radians(0.05)
    assert _axis_angle([0, 0, 1], 0.0) == pytest.approx(np.eye(3))


def test_step_scale_levels_clamp_at_both_ends(robot):
    device, _ = robot
    assert device.step_scale == 1.0
    assert [device.change_step_scale(1) for _ in range(3)] == [2.0, 3.0, 3.0]
    assert [device.change_step_scale(-1) for _ in range(5)] == [2.0, 1.0, 0.5, 0.25, 0.25]


@pytest.mark.parametrize("scale,step,speed", [(0.25, 0.25, 1), (1.0, 1.0, 5), (3.0, 3.0, 10)])
def test_step_scale_sets_joint_step_and_servo_speed(robot, scale, step, speed):
    device, controller = robot
    device.set_step_scale(scale)
    assert device.move_joint(2, 1)["joint2.pos"] == pytest.approx(step)
    assert controller.commands[-1] == ([0.0, step, 0.0, 0.0, 0.0, 0.0], speed)


def test_bigger_step_scale_moves_further_in_cartesian_space(robot):
    device, controller = robot
    distances = {}
    for scale in (0.5, 2.0):
        controller.angles = list(BENT_POSE)
        device._setpoint = list(BENT_POSE)
        device.set_step_scale(scale)
        result = device.move_cartesian(0, 1)
        targets = [result[key] for key in JOINT_KEYS]
        distances[scale] = (_flange(targets)[0, 3] - _flange(BENT_POSE)[0, 3]) * 1000
        assert max(abs(t - c) for t, c in zip(targets, BENT_POSE)) <= 2.0 * max(1, scale)
    assert distances[0.5] == pytest.approx(2.5, abs=0.1)
    assert distances[2.0] > 3 * distances[0.5]


def test_recording_send_action_keeps_fixed_joint_limit_at_big_step_scale(robot):
    device, _ = robot
    device.set_step_scale(3.0)
    action = {**dict.fromkeys(JOINT_KEYS, 0.0), "joint1.pos": 20.0}
    assert device.send_action(action)["joint1.pos"] == 2.0


def _make_device(tmp_path, monkeypatch, **config):
    controller = FakeController()
    monkeypatch.setitem(sys.modules, "pymycobot", SimpleNamespace(MechArm270=lambda *args: controller))
    device = make_robot_from_config(
        MechArm270Config(
            port="/fake", id="test", calibration_dir=tmp_path,
            calibration_verified=True, allow_experimental_motion=True, **config,
        )
    )
    return device, controller


@pytest.fixture
def policy_robot(tmp_path, monkeypatch):
    device, controller = _make_device(tmp_path, monkeypatch, policy_control=True, pump_enabled=True)
    device.connect()
    yield device, controller
    if device._controller is not None:
        device.disconnect()


def test_policy_targets_are_clipped_to_limits_and_bounded_by_measured_joints(policy_robot):
    device, controller = policy_robot
    controller.angles = [0.0, -74.0, 0.0, 0.0, 0.0, 0.0]
    device._setpoint = list(controller.angles)
    action = {**dict.fromkeys(JOINT_KEYS, 0.0), "joint1.pos": 50.0, "joint2.pos": -200.0, "pump.pos": 0.0}
    action["joint2.pos"] = -200.0  # far beyond the -74.99 limit
    sent = device.send_action(action)
    assert sent["joint1.pos"] == pytest.approx(2.0)  # +2° step from the measured 0°
    assert sent["joint2.pos"] == pytest.approx(-74.99)  # clipped to the limit
    assert not device._stopped


def test_policy_steps_follow_the_measured_arm_not_the_setpoint(policy_robot):
    device, controller = policy_robot
    target = {**dict.fromkeys(JOINT_KEYS, 0.0), "joint1.pos": 30.0, "pump.pos": 0.0}
    for _ in range(3):
        device.send_action(target)  # the fake arm never moves (stays at 0°)
    # Each step is bounded relative to the measured 0°, so the command stays at
    # +2° instead of running ahead to +6°.
    assert device.setpoint[0] == pytest.approx(2.0)
    assert not device._stopped


def test_policy_pump_uses_threshold(policy_robot):
    device, controller = policy_robot
    base = dict.fromkeys(JOINT_KEYS, 0.0)
    assert device.send_action({**base, "pump.pos": 0.83})["pump.pos"] == 1.0
    assert device.send_action({**base, "pump.pos": 0.2})["pump.pos"] == 0.0


def _policy_writes(controller):
    return [c for c in controller.commands if isinstance(c, tuple)]


def test_policy_commands_are_paced(policy_robot, monkeypatch):
    from lerobot_robot_mecharm import mecharm270

    device, controller = policy_robot
    clock = {"t": 100.0}
    monkeypatch.setattr(mecharm270.time, "monotonic", lambda: clock["t"])
    base = {**dict.fromkeys(JOINT_KEYS, 0.0), "pump.pos": 0.0}
    interval = device.config.policy_command_interval_s
    device.send_action({**base, "joint1.pos": 1.0})
    clock["t"] += interval / 2  # too soon: no new serial command
    device.send_action({**base, "joint1.pos": 1.5})
    assert len(_policy_writes(controller)) == 1
    clock["t"] += interval  # interval elapsed
    device.send_action({**base, "joint1.pos": 1.5})
    assert len(_policy_writes(controller)) == 2


def test_policy_skips_changes_inside_the_deadband(policy_robot, monkeypatch):
    from lerobot_robot_mecharm import mecharm270

    device, controller = policy_robot
    clock = {"t": 100.0}
    monkeypatch.setattr(mecharm270.time, "monotonic", lambda: clock["t"])
    base = {**dict.fromkeys(JOINT_KEYS, 0.0), "pump.pos": 0.0}
    device.send_action({**base, "joint1.pos": 0.1})  # 0.1° < 0.2° deadband
    assert _policy_writes(controller) == []


def test_policy_large_tracking_error_stops_the_arm(policy_robot):
    device, controller = policy_robot
    device._setpoint = [20.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # arm stuck at 0° (blocked)
    with pytest.raises(RuntimeError, match="joint1.pos is 20.0° from its commanded position"):
        device.send_action({**dict.fromkeys(JOINT_KEYS, 0.0), "pump.pos": 0.0})
    assert device._stopped
    assert controller.commands[-1] == "stop"


def test_policy_reuses_the_observation_reading(policy_robot, monkeypatch):
    device, controller = policy_robot
    reads = []
    real = controller.get_angles
    monkeypatch.setattr(controller, "get_angles", lambda: reads.append(1) or real())
    device.get_observation()
    device.send_action({**dict.fromkeys(JOINT_KEYS, 0.0), "joint1.pos": 1.0, "pump.pos": 0.0})
    assert len(reads) == 1  # one serial read per tick, not two


def test_policy_pump_has_hysteresis(policy_robot):
    device, _ = policy_robot
    base = dict.fromkeys(JOINT_KEYS, 0.0)
    assert device.send_action({**base, "pump.pos": 0.55})["pump.pos"] == 0.0  # stays off
    assert device.send_action({**base, "pump.pos": 0.7})["pump.pos"] == 1.0
    assert device.send_action({**base, "pump.pos": 0.45})["pump.pos"] == 1.0  # stays on
    assert device.send_action({**base, "pump.pos": 0.3})["pump.pos"] == 0.0


def test_dropped_joint_reading_is_retried(robot, monkeypatch):
    device, controller = robot
    replies = iter([-1, None, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]])
    monkeypatch.setattr(controller, "get_angles", lambda: next(replies))
    assert device.get_observation()["joint6.pos"] == 6.0


def test_connecting_does_not_mute_host_logging(tmp_path, monkeypatch):
    import logging

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handlers_before = list(root.handlers)

    def noisy_controller(*_args):
        # What pymycobot.setup_logging() does on construction.
        root.setLevel(logging.WARNING)
        root.addHandler(logging.StreamHandler())
        return FakeController()

    monkeypatch.setitem(sys.modules, "pymycobot", SimpleNamespace(MechArm270=noisy_controller))
    device = make_robot_from_config(
        MechArm270Config(port="/fake", id="t", calibration_dir=tmp_path, calibration_verified=True)
    )
    device.connect()
    try:
        assert root.level == logging.INFO
        assert root.handlers == handlers_before
    finally:
        device.disconnect()


def test_policy_control_is_off_by_default():
    assert MechArm270Config(port="/fake").policy_control is False


def test_policy_control_exposes_the_pump_as_a_pos_feature(policy_robot):
    device, _ = policy_robot
    # lerobot's rollout only routes ``*.pos`` features to the policy.
    assert list(device.action_features) == [*JOINT_KEYS, "pump.pos"]
    assert "pump.pos" in device.get_observation()


def test_teleoperation_keeps_the_plain_pump_feature(tmp_path, monkeypatch):
    device, _ = _make_device(tmp_path, monkeypatch, pump_enabled=True)
    assert "pump" in device.action_features and "pump.pos" not in device.action_features


def test_policy_accepts_lerobot_return_to_initial_position(policy_robot):
    device, controller = policy_robot
    initial = {k: v for k, v in device.get_observation().items() if k.endswith(".pos")}
    device.send_action(initial)  # must not raise "Action does not match"
    assert not device._stopped


def test_home_on_connect_moves_to_zero_and_waits(tmp_path, monkeypatch):
    from lerobot_robot_mecharm import mecharm270

    device, controller = _make_device(tmp_path, monkeypatch, home_on_connect=True)
    controller.angles = [20.0, -40.0, -90.0, 100.0, 30.0, 45.0]
    sleeps = []

    def arrive_after_wait(seconds):
        sleeps.append(seconds)
        controller.angles = [1.2, -0.9, 0.0, 0.0, 0.5, 0.0]  # within the 3° tolerance

    monkeypatch.setattr(mecharm270.time, "sleep", arrive_after_wait)
    device.connect()
    assert controller.commands[0] == "focus"
    assert controller.commands[1] == ([0.0] * 6, mecharm270.MAX_SERVO_SPEED)
    assert sleeps, "expected to wait for the arm to arrive"
    assert device.setpoint == [0.0] * 6
    device.disconnect()


def test_home_on_connect_aborts_if_the_arm_never_arrives(tmp_path, monkeypatch):
    from lerobot_robot_mecharm import mecharm270

    device, controller = _make_device(tmp_path, monkeypatch, home_on_connect=True)
    controller.angles = [20.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # never moves
    clock = iter([0.0, 100.0, 100.0, 100.0])
    monkeypatch.setattr(mecharm270.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(mecharm270.time, "sleep", lambda _s: None)
    with pytest.raises(RuntimeError, match="did not reach the home pose"):
        device.connect()
    assert device._controller is None  # connection cleaned up
