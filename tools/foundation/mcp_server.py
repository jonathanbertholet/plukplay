"""MCP tools for debugging and documenting the active Northstar session."""

import sys
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlencode

from mcp.server.fastmcp import FastMCP, Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.foundation.operator import (OPERATOR_URL, request, unavailable)  # noqa: E402


mcp = FastMCP('northstar-operator', instructions=(
    'Inspect the active Northstar session and log bounded attempts. Use observe first to identify '
    'the backend and check fresh feedback. The Apple Picking Jetson bridge is read-only. '
    'The preview_pose tool is for the earlier ElRobot Station integration. Use episode_begin, episode_mark, and episode_end '
    'to record evidence. The tools here perform diagnostics and recording.'))
HEADERS = {'X-Northstar': 'operator'}


def call(path, body=None, raw=False):
    try:
        return request(OPERATOR_URL + path, body, raw=raw, timeout=40, headers=HEADERS)
    except (OSError, ValueError) as error:
        raise RuntimeError(f'Northstar operator console request failed. {unavailable(error)}') from error


@mcp.tool()
def observe() -> dict:
    """Read the selected backend's current state and available camera or recorder feedback."""
    return call('/api/observe')


@mcp.tool()
def camera_frame(camera_id: str | None = None) -> Image:
    """Read a camera snapshot from the current backend."""
    query = '?' + urlencode({'camera_id': camera_id}) if camera_id else ''
    media, data = call('/api/frame' + query, raw=True)
    return Image(data=data, format='jpeg' if media == 'image/jpeg' else 'png')


@mcp.tool()
def preview_pose(arm_id: str, x: float, y: float, z: float, roll: float, pitch: float, yaw: float) -> dict:
    """Ask the Jetson-connected follower's IK to solve a target, with execution disabled. Metres and radians."""
    return call('/api/preview', {'arm_id': arm_id, 'position': dict(x=x, y=y, z=z),
                                'rpy': dict(roll=roll, pitch=pitch, yaw=yaw)})


@mcp.tool()
def episode_history() -> list[dict]:
    """Read recent attempts and their outcomes for the active backend."""
    return call('/api/runs')


@mcp.tool()
def episode_read(run_id: str) -> list[dict]:
    """Replay the saved phases, observations, and result for an attempt."""
    return call('/api/runs/' + quote(run_id, safe=''))


@mcp.tool()
def episode_begin(label: str, note: str = '', record: bool = False) -> dict:
    """Start an operator attempt. In Jetson mode, record=true starts Station capture for this attempt."""
    return call('/api/runs', dict(kind='begin', label=label, note=note, record=record))


@mcp.tool()
def episode_mark(run_id: str, label: str, note: str = '', capture: bool = False, camera_id: str | None = None) -> dict:
    """Mark a phase with current feedback and optionally save a camera frame."""
    return call('/api/runs', dict(kind='mark', run_id=run_id, label=label, note=note,
                                  capture=capture, camera_id=camera_id))


@mcp.tool()
def episode_end(run_id: str, outcome: Literal['success', 'partial', 'failed', 'blocked'], note: str = '',
                capture: bool = False, camera_id: str | None = None, apple_deposited: bool | None = None,
                distractor_disturbed: bool | None = None, cycle_seconds: float | None = None,
                failed_phase: Literal['perception', 'approach', 'seal', 'detach', 'carry', 'release'] | None = None) -> dict:
    """Finish the attempt, save its outcome and stop its linked Station capture if one was started."""
    return call('/api/runs', dict(kind='end', run_id=run_id, label='Outcome', note=note,
                                  outcome=outcome, capture=capture, camera_id=camera_id,
                                  result=dict(apple_deposited=apple_deposited, distractor_disturbed=distractor_disturbed,
                                              cycle_seconds=cycle_seconds, failed_phase=failed_phase)))


if __name__ == '__main__':
    mcp.run(transport='stdio')
