"""Authenticated MCP operations using LeLab's existing hardware workers."""

import secrets
import json
import subprocess
import sys
import threading
import time
from pathlib import Path as FilePath
from typing import Annotated, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import pump_control, record, rollout, teleoperate
from .control_commands import execute_command
from .pump_control import PumpRequest
from .calibrate import calibration_manager
from .inference_preview import preview_filename
from .mcp_access import control_start_lock, require_local_mcp
from .plukplay_releases import ReleaseProfile, release_ref
from .jobs import job_registry
from .plukplay_releases import PlukPlayOptions
from .utils.config import get_robot_record, is_robot_record_clean, is_valid_robot_name, list_robot_records

_owned: tuple[str, str] | None = None
_operation_lock = threading.Lock()


class ConnectRequest(BaseModel):
    robot_name: str
    interlock_confirmed: bool


class RecordingStart(ConnectRequest):
    dataset_repo_id: str = Field(pattern=r"^local/[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
    task: str = Field(min_length=1)
    num_episodes: int = Field(default=5, ge=1, le=1000)
    episode_time_s: int = Field(default=30, ge=1, le=3600)
    reset_time_s: int = Field(default=10, ge=0, le=3600)


class CommandRequest(BaseModel):
    key: str = Field(pattern=r"^(?:[wasdqe]|joint[1-6][+-]|r[xyz][+-]|pump-(?:on|off))$")


class SnapshotRequest(BaseModel):
    robot_name: str
    camera_name: str


class WaypointPreview(BaseModel):
    mount_pixels: dict[str, tuple[float, float]]
    pick: Literal[1, 2] = 1


class PoweredScenario(ConnectRequest, PlukPlayOptions):
    duration_s: int = Field(default=420, ge=1, le=900)


ScenarioNumber = Annotated[int, Path(ge=1, le=4)]


def _live_token(kind: str) -> str | None:
    if kind == "teleoperation" and teleoperate.teleoperation_active:
        return teleoperate.mecharm_control_token
    if kind == "recording" and record.recording_active:
        return record._mecharm_control_token
    return None


def session_owner(kind: str) -> str | None:
    token = _live_token(kind)
    if not token:
        return None
    return "mcp" if _owned == (kind, token) else "dashboard"


def _require_session(request: Request) -> str:
    if _owned is None:
        raise HTTPException(409, "This MCP client has no active control session")
    kind, token = _owned
    supplied = request.headers.get("x-mecharm-token", "")
    if _live_token(kind) != token or not secrets.compare_digest(supplied, token):
        raise HTTPException(409, "The MCP session ended or belongs to another client; reconnect explicitly")
    return kind


def _robot_settings(body: ConnectRequest) -> dict:
    if not is_valid_robot_name(body.robot_name):
        raise HTTPException(400, "Invalid robot name")
    robot = get_robot_record(body.robot_name)
    if robot is None or robot.get("robot_type") != "mecharm270":
        raise HTTPException(400, "Choose a saved MechArm270 robot")
    if not robot.get("calibration_verified") or not body.interlock_confirmed:
        raise HTTPException(400, "Verified calibration and confirmed workspace interlock are required")
    if not robot.get("follower_port", "").strip():
        raise HTTPException(400, "The saved robot has no serial port")
    return robot


def _status(kind: str) -> dict:
    status = (
        teleoperate.handle_teleoperation_status()
        if kind == "teleoperation" else record.handle_recording_status()
    )
    return {**status, "control_owner": session_owner(kind)}


def resolve_camera(configured: dict, available: list[dict]) -> dict:
    if configured.get("unique_id"):
        key, value = "unique_id", configured["unique_id"]
    elif configured.get("device_name"):
        key, value = "name", configured["device_name"]
    else:
        key, value = "index", configured.get("camera_index")
    matches = [cam for cam in available if cam.get("available", True) and cam.get(key) == value]
    if len(matches) != 1:
        raise HTTPException(409, f"Camera {value!r} is absent or ambiguous. Check the station camera binding.")
    return matches[0]


def start_powered_scenario(scenario: int, body: PoweredScenario, list_cameras, *, checkpoint_path=None):
    from .plukplay_power import (
        SUPPORTED_CAMERA_FPS, frame_registration, joint_pose, plukplay_checkpoint, tree_boundary_enabled,
    )
    robot = _robot_settings(body)
    try:
        if not tree_boundary_enabled() and not body.registered_tree_confirmed:
            raise ValueError("Confirm the registered Northstar tree geometry or start LeLab with its tree boundary profile")
        checkpoint = plukplay_checkpoint(scenario, checkpoint_path)
        poses = body.poses
        if body.use_training_poses:
            from .plukplay_releases import training_pose_profile
            if body.mode != "supervised" or poses or not body.registered_tree_confirmed:
                raise ValueError("Choose supervised M6 with the recorded layout to use the training poses")
            profile = training_pose_profile(scenario, checkpoint)
            if profile is None:
                raise ValueError("Training poses are available for the starttrial1 Stage 1 release")
            poses = profile["poses"]
        if body.mode == "supervised" and scenario != 1:
            raise ValueError("Supervised harvest is available for Stage 1 M6")
        pixels = body.mount_pixels
        if pixels is None and body.mode in ("step", "supervised") and body.same_camera_setup:
            from .stage4 import WORKSPACE, recorded_mount_pixels
            spec = json.loads((checkpoint / "waypoints.json").read_text())
            if spec.get("station_profile") == "starttrial1":
                pixels = json.loads((checkpoint / "recorded-station.json").read_text())["mount_pixels"]
            else:
                pixels = recorded_mount_pixels(WORKSPACE / "data/clean_set_magnet_map_152304/magnet_contact_poses.csv")
        if not pixels:
            raise ValueError("Supply the current eight mount pixels. The single-step and supervised M6 modes also support the recorded camera setup.")
        frame_registration(pixels)
        if body.mode == "step" and body.j1_deadband_deg:
            raise ValueError("The single encoder step uses uncompensated motor targets")
        if body.mode != "step" and not poses:
            raise ValueError("Supply the measured approach pose(s) for the visible apple(s)")
        if body.mode == "supervised":
            if ("M6.approach" not in poses or "drop.1" not in poses or
                    not {"M6.contact", "M6.apple_1.contact", "M6.apple_2.contact"}.intersection(poses)):
                raise ValueError("Teach the M6 standoff, current apple contact and red-basket release poses")
        for pose in poses.values():
            joint_pose(pose)
        if body.mode == "run":
            path = FilePath(body.feedback or "")
            if not path.is_absolute() or not path.is_file():
                raise ValueError("A live station feedback file is required for harvest")
        elif body.feedback is not None:
            raise ValueError("Only instrumented harvest takes a live feedback file")
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
    with control_start_lock:
        rollout.handle_inference_status()
        if (calibration_manager.get_status().calibration_active or record.recording_active
                or teleoperate.teleoperation_active or rollout.inference_active):
            raise HTTPException(409, "Stop the active hardware workflow before starting a scenario")
        cameras = [cam for cam in robot.get("cameras", []) if cam.get("name") == "standing_cam"]
        if len(cameras) != 1 or not (cameras[0].get("unique_id") or cameras[0].get("device_name")):
            raise HTTPException(409, "Bind standing_cam to the station camera by name or unique ID")
        cam = cameras[0]
        if (cam.get("width"), cam.get("height")) != (640, 480) or cam.get("fps") not in SUPPORTED_CAMERA_FPS:
            raise HTTPException(409, "Save standing_cam at 640 × 480 and select 30 or 60 fps for this camera")
        source_fps = cam.get("source_fps", cam["fps"])
        if source_fps not in SUPPORTED_CAMERA_FPS or source_fps > cam["fps"]:
            raise HTTPException(409, "The camera source rate must be 30 or 60 fps and fit its capture mode")
        current = resolve_camera(cam, list_cameras().get("cameras", []))
        run_id = secrets.token_urlsafe(24)
        result = rollout.handle_start_inference(rollout.InferenceRequest(
            robot_type="mecharm270", follower_port=robot["follower_port"], follower_config=robot["follower_config"],
            calibration_verified=True, interlock_confirmed=True, home_before_start=False,
            policy_ref=str(checkpoint), duration_s=body.duration_s,
            cameras={"standing_cam": {**cam, "type": "opencv", "camera_index": current["index"]}},
        ), plukplay={"run_id": run_id, "scenario": scenario, "feedback": body.feedback, "mode": body.mode,
                     "j1_deadband_deg": body.j1_deadband_deg,
                     "station": {"poses": poses, "mount_pixels": pixels, "use_training_poses": body.use_training_poses}})
        if not result.get("success"):
            raise HTTPException(result.get("status_code", 500), result["message"])
        return {**result, "run_id": run_id}


def measured_plukplay_pose(robot_name: str):
    robot = get_robot_record(robot_name) if is_valid_robot_name(robot_name) else None
    owner = teleoperate.current_robot
    if (not robot or robot.get("robot_type") != "mecharm270" or not teleoperate.teleoperation_active
            or not teleoperate.mecharm_control_token or owner is None
            or owner.config.port != robot.get("follower_port")):
        raise HTTPException(409, "Start teleoperation on this saved MechArm to teach its measured pose")
    status = teleoperate.handle_teleoperation_status()
    if status["observed_at"] is None or not 0 <= time.time() - status["observed_at"] <= .25:
        raise HTTPException(409, "No fresh encoder reading from the teleoperation owner")
    from lerobot_robot_mecharm.mecharm270 import JOINT_KEYS
    try:
        return {"joints": [status["observation"][k] for k in JOINT_KEYS]}
    except KeyError as error:
        raise HTTPException(409, "Incomplete encoder observation") from error


def create_router(manager, list_cameras: Callable[[], dict]) -> APIRouter:
    router = APIRouter(prefix="/mcp", dependencies=[Depends(require_local_mcp)])

    def waypoint_preview(scenario: int, body: WaypointPreview, *, legacy: bool = False, profile: ReleaseProfile = "sim"):
        if body.pick == 2 and (scenario != 4 or legacy):
            raise HTTPException(422, "Pick 2 is available for the PlukPlay Scenario 4 preview")
        sample = record._stage4_sample
        if (not record.recording_active or sample is None or sample[0] is None
                or sample[0] != record._mecharm_control_token or time.monotonic() - sample[1] > .25):
            raise HTTPException(409, "A fresh standing-camera and encoder sample from an active MechArm recording is required")
        _, captured, image, state = sample
        try:
            from .stage4 import frame_registration, plukplay_checkpoint, shadow_observation

            checkpoint = plukplay_checkpoint(scenario, release_ref(scenario, profile))
            result = shadow_observation(image, state, captured, checkpoint, frame_registration(body.mount_pixels),
                                        scenario=None if legacy else scenario, pick=body.pick)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except (ImportError, OSError, RuntimeError) as error:
            raise HTTPException(503, f"Unable to preview Scenario {scenario}: {error}") from error
        return result if legacy else {"scenario": scenario, "repo_id": f"plukplay/{checkpoint.name}", **result}

    @router.post("/stage4/preview")
    def stage4_preview(body: WaypointPreview):
        return waypoint_preview(4, body, legacy=True)

    @router.post("/plukplay/{scenario}/load")
    def plukplay_load(scenario: ScenarioNumber, profile: ReleaseProfile = "sim"):
        try:
            from .stage4 import Stage4Decoder, plukplay_checkpoint

            checkpoint = plukplay_checkpoint(scenario, release_ref(scenario, profile))
            decoder = Stage4Decoder(checkpoint)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise HTTPException(503, f"Unable to load Scenario {scenario}: {error}") from error
        return {
            "scenario": scenario, "repo_id": f"plukplay/{checkpoint.name}",
            "checkpoint": str(checkpoint), "device": decoder.policy.device, "status": "loaded",
        }

    @router.post("/plukplay/{scenario}/preview")
    def plukplay_preview(scenario: ScenarioNumber, body: WaypointPreview, profile: ReleaseProfile = "sim"):
        return waypoint_preview(scenario, body, profile=profile)

    @router.get("/plukplay/pose/{robot_name}")
    def plukplay_pose(robot_name: str):
        return measured_plukplay_pose(robot_name)

    @router.post("/plukplay/{scenario}/start")
    def plukplay_start(scenario: ScenarioNumber, body: PoweredScenario, profile: ReleaseProfile = "sim"):
        return start_powered_scenario(scenario, body, list_cameras, checkpoint_path=release_ref(scenario, profile))

    @router.post("/plukplay/runs/{run_id}/heartbeat")
    def plukplay_heartbeat(run_id: str):
        try:
            return rollout.plukplay_heartbeat(run_id)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @router.post("/plukplay/runs/{run_id}/stop")
    def plukplay_stop(run_id: str):
        with control_start_lock:
            result = rollout.handle_stop_inference(plukplay_id=run_id)
            if not result["success"]:
                raise HTTPException(409, result["message"])
            return result

    @router.get("/pump/status/{robot_name}")
    def pump_status(robot_name: str):
        return pump_control.get_pump_status(robot_name)

    @router.post("/pump")
    def pump(body: PumpRequest):
        return pump_control.set_pump(body.robot_name, body.enabled, source="mcp")

    @router.get("/observe")
    def observe():
        # Linux camera discovery opens devices. During capture, report the
        # existing session's cameras without probing them a second time.
        if record.recording_active:
            camera_info = [
                {**camera, "name": name, "owner": "recording"}
                for name, camera in (record.recording_config.cameras if record.recording_config else {}).items()
            ]
        elif rollout.inference_active:
            with rollout._preview_lock:
                camera_info = [{"name": name, "owner": "inference"} for name in rollout._inference_camera_keys]
        else:
            camera_info = list_cameras().get("cameras", [])
        return {
            "backend": "lelab-mecharm270-physical", "timestamp": time.time(),
            "robots": [{**robot, "is_clean": is_robot_record_clean(robot)} for robot in list_robot_records()],
            "teleoperation": _status("teleoperation"),
            "recording": _status("recording"),
            "inference": rollout.handle_inference_status(),
            "cameras": camera_info,
            "jobs": job_registry.list(limit=10),
        }

    @router.post("/connect")
    def connect(body: ConnectRequest):
        global _owned
        robot = _robot_settings(body)
        with control_start_lock:
            result = teleoperate.handle_start_teleoperation(
                teleoperate.TeleoperateRequest(
                    robot_type="mecharm270", calibration_verified=True,
                    interlock_confirmed=True, leader_port="", leader_config="",
                    follower_port=robot["follower_port"], follower_config=robot["follower_config"],
                ), manager,
            )
            if not result.get("success"):
                raise HTTPException(409, result.get("message", "Could not connect"))
            _owned = ("teleoperation", result["control_token"])
        return {**result, "mode": "teleoperation"}

    @router.post("/recording/start")
    def start_recording(body: RecordingStart):
        global _owned
        robot = _robot_settings(body)
        with control_start_lock:
            if calibration_manager.get_status().calibration_active:
                raise HTTPException(409, "Calibration is active; stop it before recording")
            if teleoperate.teleoperation_active or record.recording_active or rollout.inference_active:
                raise HTTPException(409, "Another hardware workflow is already active; stop its owning controller first")
            configured_cameras = robot.get("cameras", [])
            available = list_cameras().get("cameras", []) if configured_cameras else []
            cameras = {
                camera["name"]: {
                    **camera, "type": "opencv",
                    "camera_index": resolve_camera(camera, available)["index"],
                }
                for camera in configured_cameras
            }
            result = record.handle_start_recording(record.RecordingRequest(
                robot_type="mecharm270", calibration_verified=True, interlock_confirmed=True,
                leader_port="", leader_config="", follower_port=robot["follower_port"],
                follower_config=robot["follower_config"], dataset_repo_id=body.dataset_repo_id,
                single_task=body.task, num_episodes=body.num_episodes,
                episode_time_s=body.episode_time_s, reset_time_s=body.reset_time_s,
                cameras=cameras, mecharm_control_mode="teleop", push_to_hub=False,
            ))
            if not result.get("success"):
                raise HTTPException(409, result.get("message", "Could not start recording"))
            _owned = ("recording", result["control_token"])
        return {**result, "mode": "recording"}

    @router.post("/heartbeat")
    def heartbeat(request: Request):
        kind = _require_session(request)
        if kind == "teleoperation":
            teleoperate.mecharm_heartbeat = time.monotonic()
        else:
            record._mecharm_heartbeat = time.monotonic()
        return {"success": True}

    @router.post("/disconnect")
    def disconnect(request: Request):
        # Never stop a session started by the browser or a different MCP process.
        with control_start_lock:
            kind = _require_session(request)
            result = (
                teleoperate.handle_stop_teleoperation()
                if kind == "teleoperation" else record.handle_stop_recording()
            )
            if not result.get("success"):
                raise HTTPException(409, result.get("message", "Shutdown is still pending"))
            return result

    @router.post("/command")
    def command(body: CommandRequest, request: Request):
        kind = _require_session(request)
        try:
            return execute_command(kind, body.key, expected_token=request.headers.get("x-mecharm-token"))
        except TimeoutError as error:
            raise HTTPException(504, str(error)) from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @router.post("/recording/episode/{action}")
    def episode(action: Literal["next", "rerecord"], request: Request):
        with _operation_lock:
            if _require_session(request) != "recording":
                raise HTTPException(409, "No MCP recording session")
            return (
                record.handle_exit_early() if action == "next"
                else record.handle_rerecord_episode()
            )

    def snapshot(body: SnapshotRequest):
        if not is_valid_robot_name(body.robot_name):
            raise HTTPException(400, "Invalid robot name")
        robot = get_robot_record(body.robot_name)
        configured = next((
            camera for camera in (robot or {}).get("cameras", [])
            if camera.get("name") == body.camera_name
        ), None)
        if configured is None:
            raise HTTPException(404, "Camera is not configured for this robot")
        source = "idle_capture"
        captured_at = time.time()
        if record.recording_active:
            source = "recording_buffer"
            if not record.recording_config or record.recording_config.follower_port != (robot or {}).get("follower_port"):
                raise HTTPException(409, "The active recording belongs to a different robot")
            camera = record.current_robot.cameras.get(body.camera_name) if record.current_robot else None
            if camera is None:
                raise HTTPException(409, "That camera is not available in the active recording")
            try:
                frame = camera.read_latest(max_age_ms=1000)
            except Exception as error:
                raise HTTPException(409, f"No fresh recording frame: {error}") from error
            import cv2
            ok, image = cv2.imencode(".jpg", cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
            if not ok:
                raise HTTPException(503, "Could not encode the recording frame")
            data = image.tobytes()
        elif rollout.inference_active:
            source = "inference_buffer"
            with rollout._preview_lock:
                directory = rollout._inference_preview_dir
                keys = list(rollout._inference_camera_keys)
            if directory is None or body.camera_name not in keys:
                raise HTTPException(409, "That camera has no active inference preview")
            path = directory / preview_filename(body.camera_name)
            try:
                captured_at = path.stat().st_mtime
                data = path.read_bytes()
            except OSError as error:
                raise HTTPException(409, "No inference frame is available yet") from error
            if time.time() - captured_at > 2:
                raise HTTPException(409, "The inference frame is stale")
        else:
            cameras = list_cameras().get("cameras", [])
            selected = resolve_camera(configured, cameras)
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "lelab.camera_snapshot", "--index", str(selected["index"]),
                     "--width", str(min(1920, max(160, int(configured.get("width", 640))))),
                     "--height", str(min(1080, max(120, int(configured.get("height", 480)))))],
                    capture_output=True, timeout=12, check=True,
                )
            except subprocess.TimeoutExpired as error:
                raise HTTPException(504, "Camera capture timed out; check permissions and close competing camera previews") from error
            except subprocess.CalledProcessError as error:
                detail = error.stderr.decode(errors="replace")[-1500:]
                raise HTTPException(503, f"Camera capture failed: {detail}") from error
            data = result.stdout
            captured_at = time.time()
        if not data.startswith(b"\xff\xd8") or len(data) > 8 * 1024 * 1024:
            raise HTTPException(503, "Camera did not return a valid bounded JPEG")
        return Response(data, media_type="image/jpeg", headers={
            "Cache-Control": "no-store", "X-Frame-Source": source,
            "X-Captured-At": str(captured_at),
        })

    @router.post("/camera-frame")
    def camera_frame(body: SnapshotRequest):
        # Serialize temporary camera ownership against all hardware starts.
        with control_start_lock:
            return snapshot(body)

    return router
