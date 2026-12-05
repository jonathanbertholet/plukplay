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

import logging
import math
import queue
import secrets
import threading
import time
from typing import Any, Literal

from pydantic import BaseModel

from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig
from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

from .utils.config import setup_calibration_files
from .utils.devices import safe_disconnect_device
from .control_commands import command_finished

logger = logging.getLogger(__name__)

# Global variables for teleoperation state
teleoperation_active = False
teleoperation_thread: threading.Thread | None = None
current_robot = None
current_teleop = None
# Guards the start path; the worker owns disconnect so stop() does not race.
_state_lock = threading.Lock()
mecharm_control_token: str | None = None
mecharm_heartbeat = 0.0
# Repeated clicks queue up (bounded so a held key cannot run far ahead of the arm).
MECHARM_QUEUE_SIZE = 8
# A queued command older than this is dropped instead of executed late.
MECHARM_COMMAND_MAX_AGE_S = 2.0
mecharm_commands: queue.Queue[tuple[float, str]] = queue.Queue(maxsize=MECHARM_QUEUE_SIZE)
mecharm_observation: dict[str, float] = {}
mecharm_observed_at: float | None = None
mecharm_error: str | None = None
mecharm_command_error: str | None = None
# Per-session counts of executed / rejected commands, so a client can tell how
# many of the steps it sent actually moved the arm (e.g. to undo exactly those).
mecharm_commands_executed = 0
mecharm_commands_rejected = 0
# Base-frame 5 mm end-effector steps: (axis, direction); x forward, y left, z up.
MECHARM_CARTESIAN_COMMANDS = {
    "w": (0, 1),
    "s": (0, -1),
    "a": (1, 1),
    "d": (1, -1),
    "q": (2, 1),
    "e": (2, -1),
}
# Base-frame tool rotations about the flange point: "r<axis><sign>" -> (axis, direction).
MECHARM_ORIENTATION_COMMANDS = {
    f"r{name}{sign}": (axis, direction)
    for axis, name in enumerate("xyz")
    for sign, direction in (("+", 1), ("-", -1))
}
MECHARM_SERVO_COMMANDS = ("release", "focus")
MECHARM_STEP_SCALE_COMMANDS = {"slower": -1, "faster": 1}
MECHARM_PUMP_COMMANDS = {"pump-on": True, "pump-off": False}
active_robot_type = "so101"
_stop_requested = threading.Event()


class TeleoperateRequest(BaseModel):
    leader_port: str
    follower_port: str
    leader_config: str
    follower_config: str
    robot_type: Literal["so101", "mecharm270"] = "so101"
    calibration_verified: bool = False
    interlock_confirmed: bool = False


def get_joint_positions_from_robot(robot) -> dict[str, float]:
    """
    Extract current joint positions from the robot and convert to URDF joint format.

    lerobot drives the SO-101 with ``use_degrees=True`` by default, so each
    ``observation["<motor>.pos"]`` is already the joint angle in degrees relative
    to the calibration center — which is also the URDF's zero pose. The URDF
    joint value is therefore just that angle converted to radians, for every
    joint. (The gripper reports 0–100 rather than degrees, but that range lands
    inside the Jaw limit, matching the open/closed sweep.)

    Args:
        robot: The robot instance (SO101Follower)

    Returns:
        Dictionary mapping URDF joint names to radian values
    """
    motor_to_urdf_mapping = {
        "shoulder_pan": "Rotation",
        "shoulder_lift": "Pitch",
        "elbow_flex": "Elbow",
        "wrist_flex": "Wrist_Pitch",
        "wrist_roll": "Wrist_Roll",
        "gripper": "Jaw",
    }

    try:
        observation = robot.get_observation()

        joint_positions: dict[str, float] = {}
        debug_rows = []
        for motor_name, urdf_joint_name in motor_to_urdf_mapping.items():
            motor_key = f"{motor_name}.pos"
            if motor_key not in observation:
                logger.warning(f"Motor {motor_key} not found in observation")
                joint_positions[urdf_joint_name] = 0.0
                continue

            angle_degrees = observation[motor_key]
            joint_positions[urdf_joint_name] = angle_degrees * math.pi / 180.0
            debug_rows.append(f"{motor_name:14s} {angle_degrees:+8.2f}° → {urdf_joint_name:11s}")

        # Throttled debug print (~once per second at 20 Hz broadcast).
        now = time.time()
        if now - getattr(get_joint_positions_from_robot, "_last_log", 0) > 1.0:
            get_joint_positions_from_robot._last_log = now
            logger.info("[joint-debug]\n  " + "\n  ".join(debug_rows))

        return joint_positions

    except Exception as e:
        logger.error(f"Error getting joint positions: {e}")
        return dict.fromkeys(motor_to_urdf_mapping.values(), 0.0)


def _safe_disconnect(device) -> None:
    """Disconnect a robot/teleop device, swallowing (but logging) any error.

    Used on the connection-failure cleanup path so one device's failure can't
    leave the other holding its serial port open.
    """
    safe_disconnect_device(device, logger)


def handle_start_teleoperation(request: TeleoperateRequest, websocket_manager=None) -> dict[str, Any]:
    """Handle start teleoperation request.

    Connects to both arms *synchronously* so that a connection failure (arm
    unplugged, port busy, power off) is reported back to the caller, rather than
    dying silently in the worker thread while the API has already claimed
    success. Only the teleoperation loop runs in the background thread.
    """
    global teleoperation_active, teleoperation_thread, current_robot, current_teleop
    global mecharm_error, mecharm_command_error, active_robot_type

    from . import record as _record, rollout as _rollout

    with _state_lock:
        if teleoperation_active or (teleoperation_thread is not None and teleoperation_thread.is_alive()):
            return {"success": False, "message": "Teleoperation is already active"}
        if _record.recording_active:
            return {"success": False, "message": "Recording is currently active. Stop it first."}
        if _rollout.inference_active:
            return {"success": False, "message": "Inference is currently active. Stop it first."}
        teleoperation_active = True
        _stop_requested.clear()
        active_robot_type = request.robot_type
        mecharm_error = None
        mecharm_command_error = None

    robot = None
    teleop_device = None
    try:
        if request.robot_type == "mecharm270":
            return _start_mecharm_teleoperation(request)
        logger.info(
            f"Starting teleoperation with leader port: {request.leader_port}, follower port: {request.follower_port}"
        )

        # Setup calibration files
        leader_config_name, follower_config_name = setup_calibration_files(
            request.leader_config, request.follower_config
        )

        # Create robot and teleop configs
        robot_config = SO101FollowerConfig(
            port=request.follower_port,
            id=follower_config_name,
        )

        teleop_config = SO101LeaderConfig(
            port=request.leader_port,
            id=leader_config_name,
        )

        # Connect synchronously. If either device fails to connect, clean up the
        # other (so its serial port is released) and report the error — do NOT
        # leave the caller thinking teleoperation started.
        logger.info("Initializing robot and teleop device...")
        robot = SO101Follower(robot_config)
        teleop_device = SO101Leader(teleop_config)

        # Connect each arm separately so the error names which one failed and
        # tells the user what to do, instead of a generic "failed to start".
        logger.info("Connecting to follower arm...")
        try:
            robot.bus.connect()
        except Exception as e:
            raise RuntimeError(
                f"Could not connect to the follower arm on {request.follower_port}. "
                "Make sure it's plugged in and powered on, then try again."
            ) from e

        logger.info("Connecting to leader arm...")
        try:
            teleop_device.bus.connect()
        except Exception as e:
            raise RuntimeError(
                f"Could not connect to the leader arm on {request.leader_port}. "
                "Make sure it's plugged in and powered on, then try again."
            ) from e

        # Write calibration to motors' memory
        logger.info("Writing calibration to motors...")
        robot.bus.write_calibration(robot.calibration)
        teleop_device.bus.write_calibration(teleop_device.calibration)

        # Connect cameras and configure motors
        logger.info("Connecting cameras and configuring motors...")
        for cam in robot.cameras.values():
            cam.connect()
        robot.configure()
        teleop_device.configure()
        logger.info("Successfully connected to both devices")

        current_robot = robot
        current_teleop = teleop_device

        # Stream the arms in the background; the worker owns disconnect so stop()
        # does not race the serial bus from the request thread.
        def teleoperation_worker():
            global teleoperation_active, current_robot, current_teleop

            logger.info("Starting teleoperation loop...")
            try:
                last_broadcast_time = 0
                broadcast_interval = 0.05  # 20 FPS

                while teleoperation_active:
                    action = teleop_device.get_action()
                    robot.send_action(action)

                    current_time = time.time()
                    if current_time - last_broadcast_time >= broadcast_interval:
                        try:
                            joint_positions = get_joint_positions_from_robot(robot)
                            joint_data = {
                                "type": "joint_update",
                                "joints": joint_positions,
                                "timestamp": current_time,
                            }
                            if websocket_manager and websocket_manager.active_connections:
                                websocket_manager.broadcast_joint_data_sync(joint_data)
                            last_broadcast_time = current_time
                        except Exception as e:
                            logger.error(f"Error broadcasting joint data: {e}")

                    time.sleep(0.001)
            except Exception as e:
                logger.error(f"Error during teleoperation loop: {e}")
            finally:
                _safe_disconnect(robot)
                _safe_disconnect(teleop_device)
                logger.info("Teleoperation stopped")
                teleoperation_active = False
                current_robot = None
                current_teleop = None

        teleoperation_thread = threading.Thread(
            target=teleoperation_worker, name="teleoperation-worker", daemon=True
        )
        teleoperation_thread.start()

        return {
            "success": True,
            "message": "Teleoperation started successfully",
            "leader_port": request.leader_port,
            "follower_port": request.follower_port,
        }

    except Exception as e:
        # Connection (or setup) failed before the loop started: release any
        # device that did open, reset state, and surface the error.
        _safe_disconnect(robot)
        _safe_disconnect(teleop_device)
        teleoperation_active = False
        current_robot = None
        current_teleop = None
        logger.error(f"Failed to start teleoperation: {e}")
        # str(e) is already a user-facing message for the connection failures
        # raised above; the toast title supplies the "error starting" context.
        return {"success": False, "message": str(e)}


def _start_mecharm_teleoperation(request: TeleoperateRequest) -> dict[str, Any]:
    """Connect a MechArm without a dataset or leader arm."""
    from lerobot_robot_mecharm import MechArm270, MechArm270Config

    global current_robot, teleoperation_thread, mecharm_control_token
    global mecharm_heartbeat, mecharm_observation, mecharm_observed_at, mecharm_error, mecharm_command_error
    global mecharm_commands_executed, mecharm_commands_rejected

    if not request.calibration_verified or not request.interlock_confirmed:
        raise ValueError("Confirm calibration and the working interlocked safety barrier")
    if not request.follower_port.strip():
        raise ValueError("MechArm serial port is required")
    from .calibrate import calibration_manager

    if calibration_manager.get_status().calibration_active:
        raise ValueError("Calibration is currently active. Stop it first.")
    robot = MechArm270(
        MechArm270Config(
            port=request.follower_port,
            calibration_verified=True,
            allow_experimental_motion=True,
            pump_enabled=True,
        )
    )
    try:
        robot.connect()
        robot.configure()
        mecharm_observation = robot.get_observation()
        mecharm_observed_at = time.time()
    except Exception:
        if robot.is_connected:
            _cleanup_mecharm(robot)
        raise
    current_robot = robot
    mecharm_error = None
    mecharm_command_error = None
    mecharm_commands_executed = 0
    mecharm_commands_rejected = 0
    mecharm_control_token = secrets.token_urlsafe(32)
    token = mecharm_control_token
    mecharm_heartbeat = time.monotonic()
    while not mecharm_commands.empty():
        mecharm_commands.get_nowait()
    teleoperation_thread = threading.Thread(
        target=_mecharm_worker, args=(robot,), name="mecharm-teleoperation-worker", daemon=True
    )
    try:
        teleoperation_thread.start()
    except Exception:
        mecharm_control_token = None
        _cleanup_mecharm(robot)
        raise
    return {"success": True, "message": "MechArm teleoperation started", "control_token": token}


def enqueue_mecharm_command(key: str, sent_at: float) -> None:
    """Accept only fresh bounded joint steps or pump toggles."""
    from .record import MECHARM_JOINT_COMMANDS

    if not teleoperation_active or not mecharm_control_token or _stop_requested.is_set():
        raise ValueError("No active MechArm teleoperation session")
    if (
        key != "p"
        and key not in MECHARM_JOINT_COMMANDS
        and key not in MECHARM_CARTESIAN_COMMANDS
        and key not in MECHARM_ORIENTATION_COMMANDS
        and key not in MECHARM_SERVO_COMMANDS
        and key not in MECHARM_STEP_SCALE_COMMANDS
        and key not in MECHARM_PUMP_COMMANDS
    ):
        raise ValueError("Unsupported MechArm teleoperation command")
    if abs(time.time() - sent_at) > 0.5:
        raise ValueError("Command expired")
    try:
        mecharm_commands.put_nowait((sent_at, key))
    except queue.Full as error:
        raise ValueError("Command queue is full; wait for the arm to catch up") from error


def _mecharm_worker(robot) -> None:
    """Own serial access until stopped, including watchdog and cleanup."""
    from .record import MECHARM_JOINT_COMMANDS

    global teleoperation_active, current_robot, mecharm_control_token
    global mecharm_observation, mecharm_observed_at, mecharm_error, mecharm_command_error
    global mecharm_commands_executed, mecharm_commands_rejected

    try:
        while not _stop_requested.is_set():
            if time.monotonic() - mecharm_heartbeat > 3:
                raise RuntimeError("MechArm control heartbeat lost; teleoperation stopped")
            try:
                sent_at, key = mecharm_commands.get(timeout=0.1)
            except queue.Empty:
                key = None
            if key is not None:
                try:
                    if time.time() - sent_at > MECHARM_COMMAND_MAX_AGE_S:
                        raise ValueError("Command expired before execution")
                    if key == "p":
                        robot.set_pump(not robot.pump_commanded)
                    elif key in MECHARM_PUMP_COMMANDS:
                        robot.set_pump(MECHARM_PUMP_COMMANDS[key])
                    elif key in MECHARM_STEP_SCALE_COMMANDS:
                        robot.change_step_scale(MECHARM_STEP_SCALE_COMMANDS[key])
                    elif key == "release":
                        robot.release_servos()
                    elif key == "focus":
                        robot.focus_servos()
                    elif key in MECHARM_CARTESIAN_COMMANDS:
                        robot.move_cartesian(*MECHARM_CARTESIAN_COMMANDS[key])
                    elif key in MECHARM_ORIENTATION_COMMANDS:
                        robot.move_orientation(*MECHARM_ORIENTATION_COMMANDS[key])
                    else:
                        robot.move_joint(*MECHARM_JOINT_COMMANDS[key])
                    mecharm_command_error = None
                    mecharm_commands_executed += 1
                except ValueError as error:
                    mecharm_command_error = str(error)
                    mecharm_commands_rejected += 1
                    logger.warning("MechArm teleoperation command rejected: %s", error)
                command_finished(sent_at, key, mecharm_command_error)
            mecharm_observation = robot.get_observation()
            mecharm_observed_at = time.time()
    except Exception as error:
        mecharm_error = str(error)
        logger.exception("MechArm teleoperation failed: %s", error)
    finally:
        _cleanup_mecharm(robot)
        current_robot = None
        mecharm_control_token = None
        teleoperation_active = False


def _cleanup_mecharm(robot) -> None:
    """Attempt all shutdown actions even when a previous action fails."""
    global mecharm_error

    for label, action in (
        ("stop", robot.stop),
        ("pump off", lambda: robot.set_pump(False)),
        ("disconnect", robot.disconnect),
    ):
        try:
            action()
        except Exception as error:
            message = f"MechArm {label} failed: {error}"
            logger.error(message)
            mecharm_error = f"{mecharm_error}; {message}" if mecharm_error else message


def handle_stop_teleoperation() -> dict[str, Any]:
    """Handle stop teleoperation request.

    Signals the worker via `teleoperation_active = False` and waits for it to
    exit. The worker owns the disconnect call, so this avoids racing the
    serial bus from the request thread.
    """
    global teleoperation_active, teleoperation_thread

    if not teleoperation_active:
        return {"success": False, "message": "No teleoperation session is active"}

    logger.info("Stop teleoperation triggered from web interface")
    _stop_requested.set()
    if mecharm_control_token is None:
        teleoperation_active = False

    worker = teleoperation_thread
    if worker is not None and worker.is_alive():
        worker.join(timeout=5.0)
        if worker.is_alive():
            logger.warning("Teleoperation worker did not exit within 5s")
            return {"success": False, "message": "Robot shutdown is still pending; use physical emergency stop if needed"}
    teleoperation_thread = None

    if mecharm_error:
        return {"success": False, "message": mecharm_error}
    return {"success": True, "message": "Teleoperation stopped successfully"}


def handle_teleoperation_status() -> dict[str, Any]:
    """Handle teleoperation status request"""
    return {
        "teleoperation_active": teleoperation_active,
        "robot_type": active_robot_type,
        "observation": dict(mecharm_observation),
        "observed_at": mecharm_observed_at,
        "error": mecharm_error,
        "control_error": mecharm_command_error,
        "commands_executed": mecharm_commands_executed,
        "commands_rejected": mecharm_commands_rejected,
        "servos_released": bool(
            current_robot is not None and getattr(current_robot, "servos_released", False)
        ),
        "step_scale": (
            getattr(current_robot, "step_scale", None) if current_robot is not None else None
        ),
        "available_controls": {
            "stop_teleoperation": teleoperation_active,
        },
        "message": "Teleoperation status retrieved successfully",
    }


def handle_get_joint_positions() -> dict[str, Any]:
    """Handle get current robot joint positions request"""
    global current_robot

    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session"}

    if active_robot_type == "mecharm270":
        return {
            "success": True,
            "joint_positions": {
                key.removesuffix(".pos"): math.radians(value)
                for key, value in mecharm_observation.items()
                if key.endswith(".pos")
            },
            "timestamp": time.time(),
        }

    try:
        joint_positions = get_joint_positions_from_robot(current_robot)
        return {"success": True, "joint_positions": joint_positions, "timestamp": time.time()}
    except Exception as e:
        logger.error(f"Error getting joint positions: {e}")
        return {"success": False, "message": f"Failed to get joint positions: {str(e)}"}
