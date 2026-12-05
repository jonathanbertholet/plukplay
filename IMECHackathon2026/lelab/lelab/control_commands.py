"""Acknowledge the exact queued command, including when UI/MCP calls overlap."""

from dataclasses import dataclass, field
import threading
import time

_dispatch_lock = threading.Lock()
_pending_lock = threading.Lock()


@dataclass
class PendingCommand:
    completed: threading.Event = field(default_factory=threading.Event)
    error: str | None = None
    finished_at: float = 0.0


_pending: dict[tuple[float, str], PendingCommand] = {}


def command_finished(sent_at: float, key: str, error: str | None) -> None:
    with _pending_lock:
        pending = _pending.get((sent_at, key))
        if pending is not None:
            pending.error = error
            pending.finished_at = time.time()
            pending.completed.set()


def live_token(kind: str) -> str | None:
    from . import record, teleoperate
    if kind == "teleoperation" and teleoperate.teleoperation_active:
        return teleoperate.mecharm_control_token
    if kind == "recording" and record.recording_active:
        return record._mecharm_control_token
    return None


def execute_command(kind: str, key: str, *, expected_token: str | None = None) -> dict:
    from . import record, teleoperate
    with _dispatch_lock:
        token = live_token(kind)
        if not token or (expected_token is not None and token != expected_token):
            raise ValueError("The control session ended or belongs to another controller")
        enqueue = teleoperate.enqueue_mecharm_command if kind == "teleoperation" else record.enqueue_mecharm_command
        get_status = teleoperate.handle_teleoperation_status if kind == "teleoperation" else record.handle_recording_status
        sent_at = time.time()
        pending = PendingCommand()
        with _pending_lock:
            _pending[(sent_at, key)] = pending
        try:
            enqueue(key, sent_at)
            deadline = time.monotonic() + (4.0 if key == "pump-off" else 2.5)
            while time.monotonic() < deadline:
                if live_token(kind) != token:
                    raise ValueError("The session ended before command feedback was confirmed")
                if pending.completed.wait(0.02):
                    if pending.error:
                        raise ValueError(pending.error)
                    status = get_status()
                    if (status.get("observed_at") or 0) >= pending.finished_at:
                        return {"success": True, "command": key, "status": status}
                    time.sleep(0.02)
            raise TimeoutError("Command completion is unknown. Observe before another command; do not retry blindly")
        finally:
            with _pending_lock:
                _pending.pop((sent_at, key), None)
