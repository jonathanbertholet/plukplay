"""LeRobot joint-position adapter for a MechArm270 M5.

Motion model (measured on firmware 1.3):

* SEND_ANGLES is never acknowledged. pymycobot's ``send_angles`` then waits out
  three 0.5 s read timeouts and returns -1, so commands are written once without
  waiting for a reply.
* Loaded joints (2, 3, 5) settle ~1° short of their target under gravity, and
  joint 1 has ~1-1.5° of deadband. Stepping from the *measured* angles therefore
  makes the arm creep with every command. Steps are taken from the last
  *commanded* setpoint instead, so sag stays constant and small steps accumulate.
* Safety comes from a tracking check: before each command the measured angles
  must be close to the previous setpoint. A large deviation while the arm is not
  moving means it is blocked, collided or was moved, and latches a stop.
"""

import logging
import math
import threading
import time
from functools import cached_property
from numbers import Real

import numpy as np

from lerobot.cameras import make_cameras_from_configs
from lerobot.robots.robot import Robot

from .config import MechArm270Config

JOINT_KEYS = tuple(f"joint{index}.pos" for index in range(1, 7))
JOINT_LIMITS = (
    (-160.0, 160.0),
    (-74.99, 90.0),
    (-174.99, 45.0),
    (-154.99, 154.99),
    (-100.0, 100.0),
    (-179.9, 179.9),
)
# Measured-vs-setpoint deviation that is normal (gravity sag, deadband, motion lag).
TRACKING_TOLERANCE_DEG = 4.0
CARTESIAN_STEP_MM = 5.0
MIN_CARTESIAN_STEP_MM = 0.5
ROTATION_STEP_DEG = 3.0
MIN_ROTATION_STEP_DEG = 0.3
# Teleoperation step-size levels. Each scales the joint (1°), Cartesian (5 mm) and
# rotation (3°) step and the servo speed; above 1 it also scales the per-command
# joint limit and tracking tolerance so that bigger steps are not clipped.
STEP_SCALES = (0.25, 0.5, 1.0, 2.0, 3.0)
MAX_SERVO_SPEED = 10
HOME_POSE = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
# Arrival tolerance for homing: loaded joints settle ~1° short and joint 1 has
# ~1.5° of deadband, so "within 3°" means arrived.
HOME_TOLERANCE_DEG = 3.0
HOME_TIMEOUT_S = 45.0
# Policy control: skip a new joint command smaller than this (degrees), and stop if
# the measured pose is this far from the commanded one (blocked / collided).
POLICY_DEADBAND_DEG = 0.2
POLICY_TRACKING_LIMIT_DEG = 15.0
# Pump hysteresis for policy outputs hovering around 0.5.
PUMP_ON_ABOVE = 0.6
PUMP_OFF_BELOW = 0.4
# A reading reused from the observation is "fresh" for this long (seconds).
FRESH_READING_S = 0.25
READ_ATTEMPTS = 3
logger = logging.getLogger(__name__)


class MechArm270(Robot):
    """Read and command six joint angles in degrees."""

    config_class = MechArm270Config
    name = "mecharm270"

    def __init__(self, config: MechArm270Config):
        super().__init__(config)
        self.config = config
        self.cameras = make_cameras_from_configs(config.cameras)
        self._controller = None
        self._stopped = False
        self._serial_lock = threading.RLock()
        self._pump_state = None
        self._servos_released = False
        self._setpoint = None
        self._step_scale = 1.0
        # lerobot's rollout only feeds ``*.pos`` features to a policy, so under
        # policy control the pump is exposed as ``pump.pos`` (same position in the
        # state/action vector as ``pump`` in recorded datasets).
        self._pump_key = "pump.pos" if config.policy_control else "pump"
        self._last_write_time = 0.0
        self._last_measured: tuple[float, list[float]] | None = None

    @cached_property
    def action_features(self):
        features = dict.fromkeys(JOINT_KEYS, float)
        if self.config.pump_enabled:
            features[self._pump_key] = float
        return features

    @cached_property
    def observation_features(self):
        return {
            **self.action_features,
            **{
                name: (camera.height, camera.width, 3)
                for name, camera in self.cameras.items()
            },
        }

    @property
    def is_connected(self):
        return self._controller is not None and all(
            camera.is_connected for camera in self.cameras.values()
        )

    @property
    def is_calibrated(self):
        return self.config.calibration_verified

    @property
    def pump_commanded(self):
        return self._pump_state

    @property
    def servos_released(self):
        return self._servos_released

    @property
    def step_scale(self):
        return self._step_scale

    def set_step_scale(self, scale: float):
        if scale not in STEP_SCALES:
            raise ValueError(f"Step scale must be one of {STEP_SCALES}")
        self._step_scale = float(scale)

    def change_step_scale(self, direction: int):
        """Move one step-size level up (+1) or down (-1); returns the new scale."""
        if direction not in (-1, 1):
            raise ValueError("Invalid step-scale change")
        index = STEP_SCALES.index(self._step_scale) + direction
        self._step_scale = STEP_SCALES[max(0, min(index, len(STEP_SCALES) - 1))]
        return self._step_scale

    @property
    def _step_limit(self):
        """Per-command joint change allowed for teleoperation steps."""
        return self.config.max_relative_target * max(1.0, self._step_scale)

    @property
    def _servo_speed(self):
        scaled = round(self.config.speed * self._step_scale)
        return max(1, min(MAX_SERVO_SPEED, scaled))

    @property
    def setpoint(self):
        return None if self._setpoint is None else list(self._setpoint)

    def calibrate(self):
        raise NotImplementedError(
            "MechArm calibration is not implemented. Verify the manufacturer calibration "
            "before setting calibration_verified=true."
        )

    def configure(self):
        if not self.is_connected:
            raise RuntimeError("MechArm is not connected")

    def connect(self, calibrate: bool = True):
        if self._controller is not None:
            raise RuntimeError("MechArm is already connected")
        if not self.is_calibrated:
            self.calibrate()

        from pymycobot import MechArm270 as Controller

        # pymycobot's setup_logging() sets the *root* logger to WARNING and adds its
        # own handler on every controller construction, which silences the host
        # application's INFO logs (e.g. lerobot's "Rollout setup complete"). Undo it.
        root = logging.getLogger()
        saved_level, saved_handlers = root.level, list(root.handlers)
        try:
            controller = Controller(self.config.port, self.config.baudrate)
        finally:
            root.setLevel(saved_level)
            for handler in list(root.handlers):
                if handler not in saved_handlers:
                    root.removeHandler(handler)
        self._controller = controller
        try:
            if controller.is_power_on() != 1:
                raise RuntimeError(
                    "MechArm power is off or its status could not be read"
                )
            self._setpoint = self._read_angles(controller)
            if self.config.pump_enabled:
                self.set_pump(False)
            if self.config.home_on_connect:
                self._move_home()
            for camera in self.cameras.values():
                camera.connect()
        except Exception:
            try:
                if self.config.pump_enabled:
                    self.set_pump(False)
            finally:
                try:
                    for camera in self.cameras.values():
                        if camera.is_connected:
                            camera.disconnect()
                finally:
                    self._controller = None
                    self._setpoint = None
                    controller.close()
            raise
        self._stopped = False
        self._servos_released = False

    def _move_home(self):
        """Enforce the servos and move to HOME_POSE, waiting until the arm arrives."""
        if not self.config.allow_experimental_motion:
            raise RuntimeError("Experimental MechArm motion is disabled")
        controller = self._controller
        controller.focus_all_servos()  # servos may still be released from hand guiding
        self._setpoint = self._read_angles(controller)
        logger.info("Moving MechArm to the home pose %s", list(HOME_POSE))
        saved_scale = self._step_scale
        self._step_scale = STEP_SCALES[-1]  # top (capped) servo speed for the long move
        try:
            self._write_angles(list(HOME_POSE))
        finally:
            self._step_scale = saved_scale
        deadline = time.monotonic() + HOME_TIMEOUT_S
        while True:
            measured = self._read_angles(controller)
            error = max(abs(m - h) for m, h in zip(measured, HOME_POSE, strict=True))
            if error <= HOME_TOLERANCE_DEG:
                break
            if time.monotonic() >= deadline:
                controller.stop()
                raise RuntimeError(
                    f"MechArm did not reach the home pose within {HOME_TIMEOUT_S:.0f} s "
                    f"(largest joint error {error:.1f}°, measured={measured}); check for obstructions"
                )
            time.sleep(0.2)
        self._setpoint = list(HOME_POSE)
        logger.info("MechArm at home pose (measured=%s)", measured)

    @staticmethod
    def _read_angles(controller):
        """Read the six joint angles, retrying a dropped or garbled serial reply."""
        for attempt in range(READ_ATTEMPTS):
            angles = controller.get_angles()
            if (
                isinstance(angles, (tuple, list))
                and len(angles) == len(JOINT_KEYS)
                and all(isinstance(v, Real) and math.isfinite(v) for v in angles)
            ):
                return [float(value) for value in angles]
            if attempt < READ_ATTEMPTS - 1:
                time.sleep(0.02)
        raise RuntimeError("MechArm returned invalid joint readings")

    def get_observation(self):
        with self._serial_lock:
            if not self.is_connected:
                raise RuntimeError("MechArm is not connected")
            angles = self._read_angles(self._controller)
            self._last_measured = (time.monotonic(), angles)
            observation = dict(zip(JOINT_KEYS, angles, strict=True))
            if self.config.pump_enabled:
                if self._pump_state is None:
                    raise RuntimeError("Pump state has not been initialized")
                observation[self._pump_key] = float(self._pump_state)
        for name, camera in self.cameras.items():
            observation[name] = camera.async_read()
        return observation

    # ------------------------------------------------------------------ motion

    def _require_ready(self):
        if not self.config.allow_experimental_motion:
            raise RuntimeError("Experimental MechArm motion is disabled")
        if not self.is_connected:
            raise RuntimeError("MechArm is not connected")
        if self._stopped:
            raise RuntimeError(
                "MechArm was stopped; disconnect and inspect it before reconnecting"
            )
        if self._servos_released or self._setpoint is None:
            raise ValueError("Servos are released; enforce them before moving")

    def _check_tracking(self):
        """Compare measured angles with the last setpoint before commanding more."""
        measured = self._read_angles(self._controller)
        deviation = [abs(m - s) for m, s in zip(measured, self._setpoint, strict=True)]
        worst = max(range(len(deviation)), key=deviation.__getitem__)
        if deviation[worst] <= TRACKING_TOLERANCE_DEG * max(1.0, self._step_scale):
            return measured
        if self._controller.is_moving() == 1:
            raise ValueError("Arm is still catching up with earlier steps; command dropped")
        self._stopped = True
        self._controller.stop()
        raise RuntimeError(
            f"{JOINT_KEYS[worst]} is {deviation[worst]:.1f}° from its commanded position "
            "and the arm is not moving: it may be blocked, have collided or been pushed. "
            f"commanded={self._setpoint}, measured={measured}"
        )

    def _write_angles(self, targets):
        """Send SEND_ANGLES once, without waiting for the reply firmware never sends."""
        controller = self._controller
        speed = self._servo_speed
        if all(hasattr(controller, name) for name in ("_write", "_flatten", "_angle2int")):
            from pymycobot.common import DataProcessor, ProtocolCode

            controller.calibration_parameters(
                class_name=type(controller).__name__, angles=targets, speed=speed
            )
            encoded = [controller._angle2int(angle) for angle in targets]
            # DataProcessor._mesg only encodes the packet; MechArm270._mesg would
            # also write it and then block reading for a reply.
            command, _, _ = DataProcessor._mesg(
                controller, ProtocolCode.SEND_ANGLES, encoded, speed, has_reply=True
            )
            packet = controller._flatten(command)
            if getattr(controller, "thread_lock", False):
                with controller.lock:
                    controller._write(packet)
            else:
                controller._write(packet)
        else:
            controller.send_angles(list(targets), speed)

    def _command_joints(self, targets, *, tracking_checked=False):
        """Validate, tracking-check and send absolute joint targets (degrees)."""
        for key, target, (lower, upper) in zip(JOINT_KEYS, targets, JOINT_LIMITS, strict=True):
            if not isinstance(target, Real) or not math.isfinite(target):
                raise ValueError(f"{key} must be a finite number")
            if not lower <= target <= upper:
                raise ValueError(f"{key} is outside the configured joint limits")
        if not tracking_checked:
            self._check_tracking()
        targets = [float(target) for target in targets]
        if targets == self._setpoint:
            return
        try:
            self._write_angles(targets)
        except Exception:
            self._stopped = True
            try:
                self._controller.stop()
            finally:
                raise
        self._setpoint = targets

    def _sent_action(self):
        sent = dict(zip(JOINT_KEYS, self._setpoint, strict=True))
        if self.config.pump_enabled:
            sent[self._pump_key] = float(self._pump_state)
        return sent

    def send_action(self, action):
        if set(action) != set(self.action_features):
            raise ValueError("Action does not match the configured robot features")
        if self.config.policy_control:
            return self._send_policy_action(action)
        with self._serial_lock:
            self._require_ready()
            targets = []
            for key, present, (lower, upper) in zip(
                JOINT_KEYS, self._setpoint, JOINT_LIMITS, strict=True
            ):
                target = action[key]
                if not isinstance(target, Real) or not math.isfinite(target):
                    raise ValueError(f"{key} must be a finite number")
                if not lower <= target <= upper:
                    raise ValueError(f"{key} is outside the configured joint limits")
                delta = max(
                    -self.config.max_relative_target,
                    min(target - present, self.config.max_relative_target),
                )
                targets.append(present + delta)

            pump = action.get(self._pump_key)
            if self.config.pump_enabled and (
                not isinstance(pump, Real)
                or not math.isfinite(pump)
                or pump not in (0, 1)
            ):
                raise ValueError("Pump action must be 0 or 1")
            self._command_joints(targets)
            if self.config.pump_enabled and pump != self._pump_state:
                self.set_pump(bool(pump))
            return self._sent_action()

    def _send_policy_action(self, action):
        """Follow absolute targets from a policy without stopping the rollout for
        ordinary conditions: out-of-range targets are clipped, each step is bounded
        relative to the measured joints (so the command cannot run ahead of a
        slower arm), and commands are paced (``policy_command_interval_s``) so the
        firmware keeps answering reads. Uses the reading just taken for the
        observation when fresh, and never calls ``is_moving``. A measured pose far
        from the command (blocked / collided arm) latches a stop."""
        values = {}
        for key in action:
            value = action[key]
            if not isinstance(value, Real) or not math.isfinite(value):
                raise ValueError(f"{key} must be a finite number")
            values[key] = float(value)
        with self._serial_lock:
            self._require_ready()
            now = time.monotonic()
            if self._last_measured is not None and now - self._last_measured[0] <= FRESH_READING_S:
                measured = list(self._last_measured[1])
            else:
                measured = self._read_angles(self._controller)
                self._last_measured = (now, measured)
            deviation = [abs(m - s) for m, s in zip(measured, self._setpoint, strict=True)]
            worst = max(range(len(deviation)), key=deviation.__getitem__)
            if deviation[worst] > POLICY_TRACKING_LIMIT_DEG:
                self._stopped = True
                self._controller.stop()
                raise RuntimeError(
                    f"{JOINT_KEYS[worst]} is {deviation[worst]:.1f}° from its commanded position: "
                    "the arm may be blocked, have collided or been pushed. "
                    f"commanded={self._setpoint}, measured={measured}"
                )
            limit = self.config.max_relative_target
            targets = []
            for key, present, (lower, upper) in zip(
                JOINT_KEYS, measured, JOINT_LIMITS, strict=True
            ):
                target = min(max(values[key], lower), upper)
                target = present + max(-limit, min(target - present, limit))
                targets.append(min(max(target, lower), upper))
            change = max(abs(t - s) for t, s in zip(targets, self._setpoint, strict=True))
            due = now - self._last_write_time >= self.config.policy_command_interval_s
            if due and change >= POLICY_DEADBAND_DEG:
                self._command_joints(targets, tracking_checked=True)
                self._last_write_time = now
            if self.config.pump_enabled:
                level = values[self._pump_key]
                pump_on = (
                    True if level >= PUMP_ON_ABOVE
                    else False if level <= PUMP_OFF_BELOW
                    else bool(self._pump_state)
                )
                if pump_on != self._pump_state:
                    self.set_pump(pump_on)
            return self._sent_action()

    def move_joint(self, joint_id: int, direction: int):
        """Step one joint's setpoint by at most one degree without inverse kinematics."""
        if joint_id not in range(1, 7) or direction not in (-1, 1):
            raise ValueError("Invalid joint movement")
        with self._serial_lock:
            self._require_ready()
            if self.config.pump_enabled and self._pump_state is None:
                raise RuntimeError("Pump state has not been initialized")
            targets = list(self._setpoint)
            targets[joint_id - 1] += direction * min(1.0 * self._step_scale, self._step_limit)
            self._command_joints(targets)
            return self._sent_action()

    def move_tool(self, axis: int, direction: int):
        """Move the tool by 5 mm along one tool-frame translation axis."""
        return self._cartesian_step(axis, direction, tool_frame=True)

    def move_cartesian(self, axis: int, direction: int):
        """Move the end effector by 5 mm along one base-frame axis (x, y, z).

        The tool keeps pointing the same way; joint motion is bounded by the
        per-step joint limit.
        """
        return self._cartesian_step(axis, direction, tool_frame=False)

    def move_orientation(self, axis: int, direction: int):
        """Rotate the tool by up to 3° about one base-frame axis, keeping the flange in place."""
        return self._cartesian_step(axis, direction, tool_frame=False, rotate=True)

    def _solve_cartesian_targets(self, current, axis, direction, tool_frame, rotate=False):
        """Solve one step (5 mm or 3°), shrinking it to respect the per-step joint limit."""
        from .kinematics import solve_cartesian_step

        step, min_step = (
            (ROTATION_STEP_DEG * self._step_scale, MIN_ROTATION_STEP_DEG)
            if rotate
            else (CARTESIAN_STEP_MM * self._step_scale, MIN_CARTESIAN_STEP_MM)
        )
        limit = self._step_limit
        while step >= min_step:
            vector = np.zeros(3)
            vector[axis] = step * direction
            if rotate:
                targets = solve_cartesian_step(current, np.zeros(3), rotation_deg=vector)
            else:
                targets = solve_cartesian_step(current, vector, tool_frame=tool_frame)
            if targets is None:
                raise ValueError(
                    "No inverse-kinematics solution for this step: the arm is near full "
                    "stretch or a singularity. Move it back with the joint controls first."
                )
            largest = max(abs(t - c) for t, c in zip(targets, current, strict=True))
            if largest <= limit:
                for key, target, (lower, upper) in zip(
                    JOINT_KEYS, targets, JOINT_LIMITS, strict=True
                ):
                    if not lower <= target <= upper:
                        raise ValueError(f"Cartesian step would move {key} past its limit")
                return targets
            step *= min(0.9, max(0.25, 0.9 * limit / largest))
        raise ValueError(
            "Cartesian step needs too much joint motion here (near a singularity). "
            "Move the arm with the joint controls first."
        )

    def _cartesian_step(self, axis: int, direction: int, *, tool_frame: bool, rotate=False):
        if axis not in (0, 1, 2) or direction not in (-1, 1):
            raise ValueError("Invalid Cartesian movement")
        with self._serial_lock:
            self._require_ready()
            if self.config.pump_enabled and self._pump_state is None:
                raise RuntimeError("Pump state has not been initialized")
            # Solve from the commanded setpoint: it is where the servos are being
            # driven, and solving from sagged readings would make the arm creep.
            targets = self._solve_cartesian_targets(
                self._setpoint, axis, direction, tool_frame, rotate
            )
            self._command_joints(targets)
            return self._sent_action()

    # ------------------------------------------------------------ servos / pump

    def release_servos(self):
        """Cut torque on all joints so the arm can be moved by hand.

        The arm falls under gravity once released: support it first.
        Motion commands are refused until ``focus_servos()`` is called.
        """
        with self._serial_lock:
            if self._controller is None:
                raise RuntimeError("MechArm is not connected")
            self._controller.stop()
            self._servos_released = True
            self._setpoint = None
            self._controller.release_all_servos()

    def focus_servos(self):
        """Re-enable torque on all joints; the arm holds its current pose."""
        with self._serial_lock:
            if self._controller is None:
                raise RuntimeError("MechArm is not connected")
            self._controller.focus_all_servos()
            self._setpoint = self._read_angles(self._controller)
            self._servos_released = False

    def set_pump(self, enabled: bool):
        """Command the course suction pump; output state cannot be read back."""
        with self._serial_lock:
            if not self.config.pump_enabled:
                raise RuntimeError("Pump control is not configured")
            if self._controller is None:
                raise RuntimeError("MechArm is not connected")
            if enabled and self._stopped:
                raise RuntimeError("MechArm is stopped")
            try:
                if enabled:
                    self._controller.set_basic_output(2, 1)
                    self._controller.set_basic_output(5, 0)
                else:
                    try:
                        self._controller.set_basic_output(2, 0)
                    finally:
                        self._controller.set_basic_output(5, 1)
            except Exception:
                self._pump_state = None
                self._stopped = True
                self._controller.stop()
                raise
            self._pump_state = enabled

    # ------------------------------------------------------------- shutdown

    def stop(self):
        self._stopped = True
        with self._serial_lock:
            if self._controller is None:
                raise RuntimeError("MechArm is not connected")
            self._controller.stop()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                moving = self._controller.is_moving()
                if moving == 0:
                    return
                if moving != 1:
                    raise RuntimeError("Could not verify whether MechArm stopped")
                time.sleep(0.05)
            raise RuntimeError(
                "MechArm did not report stopping; disconnect motor power"
            )

    def disconnect(self):
        self._stopped = True
        try:
            with self._serial_lock:
                if self._controller is None:
                    raise RuntimeError("MechArm is not connected")
                controller = self._controller
                self._controller = None
                self._setpoint = None
                try:
                    controller.stop()
                finally:
                    controller.close()
        finally:
            for camera in self.cameras.values():
                if camera.is_connected:
                    camera.disconnect()
