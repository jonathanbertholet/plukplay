"""Independent pump commands, sharing any existing serial worker."""

import logging

from fastapi import HTTPException
from pydantic import BaseModel

from . import record, rollout, teleoperate
from .calibrate import calibration_manager
from .control_commands import execute_command
from .mcp_access import control_start_lock
from .utils.config import get_robot_record, is_valid_robot_name


class PumpRequest(BaseModel):
    robot_name: str
    enabled: bool


def _robot(name: str) -> dict:
    if not is_valid_robot_name(name):
        raise HTTPException(400, "Invalid robot name")
    robot = get_robot_record(name)
    if robot is None or robot.get("robot_type") != "mecharm270":
        raise HTTPException(400, "Choose a saved MechArm270 robot")
    if not robot.get("follower_port", "").strip():
        raise HTTPException(400, "Set the robot's serial port first")
    return robot


def get_pump_status(robot_name: str) -> dict:
    from lerobot_robot_mecharm.pump import pump_state
    robot = _robot(robot_name)
    return {
        "robot_name": robot_name, **pump_state(robot["follower_port"]),
        "independent_control": True,
        "blocked_reason": (
            "Stop policy inference before independent pump control" if rollout.inference_active
            else "Finish calibration before independent pump control" if calibration_manager.get_status().calibration_active
            else None
        ),
    }


def set_pump(robot_name: str, enabled: bool, *, source: str) -> dict:
    from lerobot_robot_mecharm.pump import command_pump
    robot = _robot(robot_name)
    port = robot["follower_port"]
    with control_start_lock:
        if calibration_manager.get_status().calibration_active:
            raise HTTPException(409, "Finish calibration before independent pump control")
        if rollout.inference_active:
            raise HTTPException(409, "Stop policy inference first; the policy could turn the pump back on")
        kind = None
        active_robot = None
        if teleoperate.teleoperation_active:
            kind, active_robot = "teleoperation", teleoperate.current_robot
        elif record.recording_active:
            kind, active_robot = "recording", record.current_robot
        if kind:
            if active_robot is None or getattr(active_robot.config, "port", None) != port:
                raise HTTPException(409, "A different robot is active, or the serial connection is still preparing")
            try:
                execute_command(kind, "pump-on" if enabled else "pump-off")
            except TimeoutError as error:
                raise HTTPException(504, str(error)) from error
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
        else:
            # Opening this SDK connection sends no joint, torque or calibration
            # commands. It lasts only for the pump sequence and then closes.
            from pymycobot import MechArm270
            controller = None
            try:
                root = logging.getLogger()
                level, handlers = root.level, list(root.handlers)
                try:
                    controller = MechArm270(port, 115200)
                finally:
                    root.setLevel(level)
                    for handler in list(root.handlers):
                        if handler not in handlers:
                            root.removeHandler(handler)
                command_pump(controller, enabled, port=port, source=source)
            except Exception as error:
                raise HTTPException(503, f"Pump command failed: {error}") from error
            finally:
                if controller is not None:
                    controller.close()
        return {"success": True, **get_pump_status(robot_name)}
