#!/usr/bin/env python3
"""STDIO MCP adapter for the local LeLab dashboard. No direct serial access."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
import threading
import time
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import TextContent, ToolAnnotations

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
TOKEN_PATH = ROOT / ".cache" / "lelab-mcp.token"
logger = logging.getLogger("lelab-mcp")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the localhost credential to another destination.
        return None


class LeLabClient:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.commands = threading.Lock()
        self.token: str | None = None
        self.mode: str | None = None
        self.deadline = 0.0
        self.generation = 0
        self.idle_timeout_s = 60
        self.shutdown = threading.Event()
        self.worker: threading.Thread | None = None

    def request(self, path: str, body=None, *, token=None, raw=False, timeout=20):
        try:
            credential = TOKEN_PATH.read_text().strip()
        except OSError as error:
            raise RuntimeError("Start or restart LeLab with ./launch.sh --no-open before using MCP") from error
        headers = {"Authorization": f"Bearer {credential}"}
        if token:
            headers["X-MechArm-Token"] = token
        data = None
        if body is not None:
            data = json.dumps(body, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        request = Request(BASE_URL + path, data=data, headers=headers)
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
                if len(payload) > 8 * 1024 * 1024:
                    raise RuntimeError("LeLab response exceeded 8 MiB")
                if raw:
                    return payload, response.headers
                result = json.loads(payload)
                if isinstance(result, dict) and (result.get("success") is False or result.get("status") == "error"):
                    raise RuntimeError(result.get("message") or result.get("error") or "LeLab operation failed")
                return result
        except HTTPError as error:
            detail = error.read(16384).decode(errors="replace")
            try:
                detail = json.loads(detail).get("detail", detail)
            except (ValueError, AttributeError):
                pass
            raise RuntimeError(f"LeLab HTTP {error.code}: {detail}") from error
        except (URLError, TimeoutError, OSError) as error:
            raise RuntimeError(f"Local LeLab request failed: {error}. Observe before retrying a mutation") from error

    def start(self) -> None:
        self.worker = threading.Thread(target=self._heartbeat, name="lelab-mcp-heartbeat", daemon=True)
        self.worker.start()

    def session_token(self, *, required=True) -> str | None:
        with self.lock:
            token = self.token
            expired = token is not None and time.monotonic() >= self.deadline
            if token and not expired:
                self.deadline = time.monotonic() + self.idle_timeout_s
                return token
        if expired:
            self.stop(expected_token=token, only_if_expired=True)
        if required:
            raise RuntimeError("No live MCP session. Observe, then connect or start_recording explicitly")
        return None

    def begin(self, path: str, body: dict, idle_timeout_s: int) -> dict:
        if not 10 <= idle_timeout_s <= 120:
            raise ValueError("idle_timeout_s must be between 10 and 120 seconds")
        with self.commands:
            with self.lock:
                if self.token:
                    raise RuntimeError("This MCP process already owns a session; stop it before starting another")
                generation = self.generation
            result = self.request(path, body)
            with self.lock:
                interrupted = self.generation != generation or self.shutdown.is_set()
                if not interrupted:
                    self.token = result["control_token"]
                    self.mode = result["mode"]
                    self.idle_timeout_s = idle_timeout_s
                    self.deadline = time.monotonic() + idle_timeout_s
            if interrupted:
                self.request("/mcp/disconnect", {}, token=result["control_token"], timeout=10)
                raise RuntimeError("Session acquisition was interrupted by a stop")
            return {key: value for key, value in result.items() if key != "control_token"} | {
                "idle_timeout_s": idle_timeout_s,
            }

    def command(self, key: str) -> dict:
        with self.commands:
            token = self.session_token()
            return self.request("/mcp/command", {"key": key}, token=token)

    def stop(self, *, expected_token=None, only_if_expired=False) -> dict:
        with self.lock:
            if expected_token and self.token != expected_token:
                return {"success": True, "message": "The previous MCP session already ended"}
            if only_if_expired and time.monotonic() < self.deadline:
                return {"success": True, "message": "The session was renewed by another tool call"}
            self.generation += 1
            token = self.token
            self.token = None
            self.mode = None
        if not token:
            return {"success": True, "message": "This MCP process has no session to stop"}
        return self.request("/mcp/disconnect", {}, token=token, timeout=10)

    def _heartbeat(self) -> None:
        while not self.shutdown.wait(0.75):
            with self.lock:
                token, deadline = self.token, self.deadline
            if not token:
                continue
            try:
                if time.monotonic() >= deadline:
                    self.stop(expected_token=token, only_if_expired=True)
                else:
                    self.request("/mcp/heartbeat", {}, token=token, timeout=1.5)
            except Exception as error:
                logger.warning("MCP control heartbeat stopped: %s", error)
                # Do not keep a physical session alive after uncertain feedback.
                # LeLab's existing three-second watchdog handles a lost connection.
                with self.lock:
                    if self.token == token:
                        self.token = None
                        self.mode = None

    def close(self) -> None:
        self.shutdown.set()
        try:
            self.stop()
        except Exception as error:
            logger.warning("Could not finish MCP shutdown; LeLab watchdog remains active: %s", error)
        if self.worker:
            self.worker.join(timeout=2)


client = LeLabClient()


@asynccontextmanager
async def lifespan(_server):
    client.start()
    try:
        yield
    finally:
        await asyncio.to_thread(client.close)


mcp = FastMCP(
    "northstar-lelab", lifespan=lifespan,
    instructions=(
        "Controls the PHYSICAL MechArm270 through local LeLab, not MuJoCo or Jetson. "
        "Observe before acquiring a session and use fresh camera snapshots and measured feedback. "
        "Only connect after the user has confirmed calibration, working interlock and clear landing area. "
        "A session belongs to one MCP process; never take over a dashboard session. "
        "Motion calls perform one bounded step and report worker acknowledgement and feedback. "
        "Do not blindly retry a timed-out command. Stop after the requested work. "
        "Idle sessions expire after 60 seconds by default; connection loss uses LeLab's existing watchdog. "
        "Pump state is commanded state, not measured vacuum. Camera tools capture only when called. "
        "Independent set_pump and pump_status work without acquiring arm teleoperation. "
        "A standalone pump-on command remains on until an explicit pump-off command. "
        "Adding MCP support does not authorize hardware tests or autonomous motion."
    ),
)
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)


@mcp.tool(annotations=READ)
def stage4_preview(mount_pixels: dict[str, list[float]]) -> dict:
    """Preview a Stage 4 waypoint chunk from the active recording with current M1–M8 image coordinates."""
    return client.request("/mcp/stage4/preview", {"mount_pixels": mount_pixels}, timeout=60)


@mcp.tool(annotations=READ)
def observe() -> dict:
    """Read saved robots, active session owners, measured state, cameras and local jobs. Does not connect the robot or change targets."""
    client.session_token(required=False)
    result = client.request("/mcp/observe")
    with client.lock:
        result["this_mcp_client"] = {
            "owns_session": client.token is not None, "mode": client.mode,
            "idle_seconds_remaining": max(0, round(client.deadline - time.monotonic())) if client.token else 0,
        }
    return result


@mcp.tool(annotations=READ)
def camera_frame(robot_name: str = "Robot", camera_name: str = "standing_cam"):
    """Return one JPEG from a saved robot camera. Reuse recording/rollout buffers; otherwise capture and release the webcam."""
    client.session_token(required=False)
    data, headers = client.request("/mcp/camera-frame", {
        "robot_name": robot_name, "camera_name": camera_name,
    }, raw=True)
    return [
        TextContent(type="text", text=json.dumps({
            "robot": robot_name, "camera": camera_name,
            "source": headers.get("X-Frame-Source"), "captured_at": headers.get("X-Captured-At"),
        })),
        Image(data=data, format="jpeg").to_image_content(),
    ]


@mcp.tool(annotations=WRITE)
def connect(robot_name: str, interlock_confirmed: bool, idle_timeout_s: int = 60) -> dict:
    """Acquire MechArm teleoperation using its saved calibration/port. Pump turns off on connect; no homing. Requires the user's physical-safety confirmation."""
    return client.begin("/mcp/connect", {
        "robot_name": robot_name, "interlock_confirmed": interlock_confirmed,
    }, idle_timeout_s)


@mcp.tool(annotations=WRITE)
def step_joint(joint: int, direction: Literal[-1, 1]) -> dict:
    """Move one joint by one degree in the given direction, subject to LeLab's existing limits."""
    if not 1 <= joint <= 6:
        raise ValueError("joint must be between 1 and 6")
    return client.command(f"joint{joint}{'+' if direction == 1 else '-'}")


@mcp.tool(annotations=WRITE)
def step_cartesian(direction: Literal["forward", "backward", "left", "right", "up", "down"]) -> dict:
    """Request one 5 mm end-effector step in the base frame. Existing IK may shrink or reject it."""
    return client.command(dict(forward="w", backward="s", left="a", right="d", up="q", down="e")[direction])


@mcp.tool(annotations=WRITE)
def step_orientation(axis: Literal["x", "y", "z"], direction: Literal[-1, 1]) -> dict:
    """Request one 3 degree tool rotation about a base-frame axis, keeping the flange position fixed."""
    return client.command(f"r{axis}{'+' if direction == 1 else '-'}")


@mcp.tool(annotations=WRITE)
def set_pump(enabled: bool, robot_name: str = "Robot") -> dict:
    """Control the pump independently of arm teleoperation. Off vents for one second, then leaves both outputs inactive. No vacuum measurement."""
    client.session_token(required=False)
    return client.request("/mcp/pump", {"robot_name": robot_name, "enabled": enabled})


@mcp.tool(annotations=READ)
def pump_status(robot_name: str = "Robot") -> dict:
    """Read the last pump command, timestamp and errors. Does not connect the arm or measure suction."""
    return client.request("/mcp/pump/status/" + quote(robot_name, safe=""))


@mcp.tool(annotations=WRITE)
def stop() -> dict:
    """Stop only this MCP process's teleoperation or recording session. Pump turns off; the physical emergency stop remains separate."""
    return client.stop()


@mcp.tool(annotations=WRITE)
def start_recording(
    robot_name: str, dataset_repo_id: str, task: str, interlock_confirmed: bool,
    num_episodes: int = 5, episode_time_s: int = 30, reset_time_s: int = 10,
    idle_timeout_s: int = 60,
) -> dict:
    """Acquire a teleoperated recording session with the saved cameras; no hand-guiding or upload. Use a local/<name> dataset ID."""
    return client.begin("/mcp/recording/start", {
        "robot_name": robot_name, "dataset_repo_id": dataset_repo_id, "task": task,
        "interlock_confirmed": interlock_confirmed, "num_episodes": num_episodes,
        "episode_time_s": episode_time_s, "reset_time_s": reset_time_s,
    }, idle_timeout_s)


@mcp.tool(annotations=WRITE)
def recording_episode(action: Literal["next", "rerecord"]) -> dict:
    """End/skip the current recording phase, or discard and re-record the current episode in this MCP session."""
    with client.commands:
        return client.request(f"/mcp/recording/episode/{action}", {}, token=client.session_token())


@mcp.tool(annotations=READ)
def datasets() -> list[dict]:
    """List local datasets already available to LeLab. Does not upload or delete data."""
    return client.request("/edit/datasets")


@mcp.tool(annotations=READ)
def training_jobs(limit: int = 10) -> dict:
    """Read local training jobs and their state."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    return client.request(f"/jobs?limit={limit}")


@mcp.tool(annotations=WRITE)
def start_training(config: dict) -> dict:
    """Start a local training job using LeLab's TrainingRequest fields. No paid cloud runner or automatic Hub upload."""
    if config.get("policy_push_to_hub"):
        raise ValueError("This tool supports local training without automatic Hub uploads")
    return client.request("/jobs/training", {"config": config, "target": {"runner": "local"}})


@mcp.tool(annotations=READ)
def training_job(job_id: str) -> dict:
    """Read one job, persisted metrics, and available checkpoints without draining the dashboard's log queue."""
    path = "/jobs/" + quote(job_id, safe="")
    return {
        "job": client.request(path), "metrics": client.request(path + "/metrics-history"),
        "checkpoints": client.request(path + "/checkpoints"),
    }


@mcp.tool(annotations=WRITE)
def control_training(job_id: str, action: Literal["pause", "resume", "stop"]) -> dict:
    """Pause, resume or stop a local training job through LeLab's existing job manager."""
    return client.request("/jobs/" + quote(job_id, safe="") + "/" + action, {})


if __name__ == "__main__":
    mcp.run(transport="stdio")
