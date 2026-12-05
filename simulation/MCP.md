# Direct simulator control

The native ElRobot viewer hosts a token-authenticated command queue on
`127.0.0.1:18890`. All MuJoCo mutations run in its simulation thread. The STDIO
MCP server uses the official Python SDK to expose that queue to Codex.

Tools: `sim_get_state`, `sim_pause`, `sim_set_joint_targets`, `sim_step`,
`sim_reset`, `sim_set_object_pose`, `sim_set_camera`, `sim_capture_frame`.

Joint targets are checked against the model's limits. Physics stepping is limited
to 1..1000 steps per call while paused. The server cannot execute arbitrary
Python, load unrelated files, connect to Station or operate physical hardware.
The bearer token lives in ignored `data/mujoco/control.token`, with mode 0600.

## Codex connection

The local registration command is:

```bash
codex mcp add northstar-mujoco -- /Users/jonathanbertholet/Projects/Northstar/simulation/.venv/bin/python /Users/jonathanbertholet/Projects/Northstar/simulation/mcp_server.py
```

Start the native viewer with [Start MuJoCo.command](../tools/launchers/Start%20MuJoCo.command). Newly configured MCP tools
may require a client MCP refresh before they appear in an already-open chat.
The workspace also has a direct MCP client for the current agent session:

```bash
simulation/.venv/bin/python simulation/agent_client.py sim_get_state
```

That command uses MCP, not GUI automation. `agent_client.py list` lists the tools.
Image results from the client are saved to ignored `data/mujoco/agent-view.png`.
Scene/controller assumptions remain documented in `simulation/README.md`.
