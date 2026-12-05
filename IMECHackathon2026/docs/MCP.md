# LeLab MCP access

The `northstar-lelab` STDIO server exposes this station's physical MechArm270
and LeLab workflows. LeLab continues to own the serial connection. Existing
MuJoCo and Jetson MCP servers are separate.

## Start and register

Install the updated locked dependencies and start LeLab from this folder:

```bash
uv sync --locked --no-dev
LELAB_MECHARM_TREE_BOUNDARY=northstar-20261203 ./launch.sh --no-open
```

After updating an already-running server, stop it with Ctrl+C and start it again
to load the MCP routes. Finish any active robot or recording session first.
The OAK-D UVC bridge remains a separate process on macOS.
The boundary profile applies to the recorded tree layout. [Station geometry and guard](../../docs/apple-picking/software.md#tree-boundary)

Register the local STDIO server with Codex, replacing the example paths with
this folder's absolute path if it moves:

```bash
codex mcp add northstar-lelab -- \
  /Users/jonathanbertholet/Projects/Northstar/IMECHackathon2026/.venv/bin/python \
  /Users/jonathanbertholet/Projects/Northstar/IMECHackathon2026/scripts/lelab_mcp.py
```

The root Northstar `mcp.json` includes the server for workspace plugin use.
The station's `mcp.json` is a template for other MCP clients: replace
`${PROJECT_ROOT}` with this folder's absolute path. It is not a shell variable
the server resolves. Newly registered tools may require a client MCP refresh
or a new chat before they appear.

LeLab creates `.cache/lelab-mcp.token` with user-only permissions on startup.
The adapter reads that credential; do not paste it into a chat or commit it.
The additional HTTP routes accept authenticated direct localhost requests,
without a browser Origin header. Dashboard origin and session checks remain in
place. The MCP process never opens the serial device itself.

## Tools

| Tool | Purpose |
| --- | --- |
| `observe` | Saved robots, active session owners, measured state and timestamps, cameras, recording/inference status, local jobs |
| `camera_frame` | One JPEG from a named camera on a saved robot, with source and time metadata |
| `connect` | Acquire teleoperation of a saved, calibrated MechArm |
| `step_joint` | One 1° joint step |
| `step_cartesian` | One requested 5 mm step in the base frame |
| `step_orientation` | One requested 3° tool rotation about a base-frame axis |
| `set_pump`, `pump_status` | Independent pump on/off and last-command status; no arm connection session required |
| `stop` | Stop only the session owned by this MCP process |
| `start_recording` | Acquire a recording session with the saved cameras and a `local/<name>` dataset ID |
| `recording_episode` | End/skip a phase or discard and re-record the current episode |
| `datasets` | Local dataset summaries |
| `training_jobs`, `training_job` | Local job state, persisted metrics, checkpoints |
| `start_training`, `control_training` | Start local training, pause, resume, stop |

Camera snapshots are requested explicitly. Recording and inference snapshots
reuse the worker's frame buffers and never reopen the active camera. Idle and
teleoperation snapshots open the configured webcam in a subprocess, capture one
image, and release it; capture has a 12-second timeout. Close a browser camera
preview first if it holds exclusive access. Grant macOS camera access to the
app running Python when asked. No image is recorded just by starting MCP.

## Control sessions

The home dashboard has **Pump on** and **Pump off** buttons on the MechArm robot
card. They also work without teleoperation. The same service handles MCP's
`set_pump(enabled, robot_name)` tool. If the arm has an active teleoperation or
recording session, pump commands go through that session's serial worker;
otherwise a short-lived connection sends only pump IO commands and closes.
Calibration and policy inference must finish before independent pump control.

Pump-off first disables the motor, pulses the exhaust for one second, and returns
both outputs high. This corrects the former off sequence that left the exhaust
output low indefinitely. The sequence follows the manufacturer's
[vertical suction pump documentation](https://docs.elephantrobotics.com/docs/mycobot_280_m5_en/4-SupportAndService/Accessories/pump.html).
Status shows the last command and any error, with no claimed physical readback.
A standalone pump-on command stays on until an explicit pump-off command;
the motion session's idle timeout does not manage a standalone pump command.

Dashboard, configuration and training pages can be open in multiple tabs. The
browser holds a Web Lock only for robot control pages; closing a tab releases it
without heartbeat-based elections. Taking over unmounts the previous tab's
controls and ends its session. Stale MechArm pages release their tab lock when
the backend reports that their session ended.

Call `observe` first. `connect` and `start_recording` require the saved
factory-calibration verification and `interlock_confirmed=true`, based on the
user's physical confirmation. They do not recalibrate or home the arm. Connecting
commands the pump off, and stopping also turns it off.

Only one live hardware workflow can start at a time. MCP refuses to take over
a dashboard session, and each MCP process keeps its own control token private.
Use the owning MCP process's `stop` before switching back to the dashboard.
Dashboard and MCP status responses identify the active controller.

The adapter sends heartbeats while it owns a session and receives tool calls.
By default, 60 seconds without a session-related tool call stops the session;
`idle_timeout_s` can be set between 10 and 120 seconds at acquisition. Process
shutdown requests a stop. If heartbeats are lost, LeLab's existing three-second
watchdog stops teleoperation/recording. Do not rely on the software stop as a
physical emergency stop.

Motion uses the existing bounded command queue, IK, limits, and freshness checks.
Each call waits for worker acknowledgement and a subsequent observation.
Acknowledgement means the target command was processed, not that a physical
goal has been reached. A timeout is an uncertain outcome: observe before another
command, without automatically retrying. Pump feedback is commanded state,
not a vacuum sensor reading.

Recording uses teleoperation with servos held; hand-guiding, servo release,
permanent zero calibration, arbitrary Python, dataset deletion, cloud compute,
uploads, and autonomous policy execution are not exposed by these MCP tools.
Policy rollout status and its available camera frames remain visible.

Implementation and registration do not run hardware tests or motion. Testing
remains with the operator.
