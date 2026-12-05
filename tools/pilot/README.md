# First behaviour pilot

A local starter for practising a small ElRobot pick-and-place workflow. It uses
the installed ElRobot URDF and inverse-kinematics solver to preview waypoints.
It exposes no physical motion, gripper, torque or calibration commands.

## Start

On the prepared Mac, double-click [Start Pilot.command](../launchers/Start%20Pilot.command)
under `tools/launchers/` or run it in Terminal. Then open **http://127.0.0.1:8765** yourself.

The launcher starts the dashboard plus a hardware-disabled Station and IK API.
No browser is opened automatically. On the first model preview, native libraries
and the ElRobot model may take a moment to load.

1. Keep the default practice task, or replace it with your event task.
2. Click **Preview plan**. The server solves the eight waypoints and checks the
   URDF's self/table collision geometry at each waypoint.
3. Click **Play rehearsal** to view the schematic sequence. Completed rehearsals
   are logged as `previewed`, never as successful physical trials.
4. Change an object/target position and preview again. Compare your observations.
5. Add a trial note or export the log. Actual hardware trials can be recorded
   manually in the log after they are performed through the event's tested tools.

The drawings show link origins and the tool point, not detailed CAD meshes.
Animation between waypoints is illustrative. Model previews use URDF limits and
an uncalibrated model seed; the schematic jaw/object animation does not model
contact or gripping physics. They do not validate calibrated servo mappings,
the swept movement path, cables or objects on the table.

## Stop

Double-click [Stop Pilot.command](../launchers/Stop%20Pilot.command), or press Ctrl+C in the launcher's Terminal.
The launcher stops its Station and IK child processes. Notes remain saved.

## Local files

- `config/pilot.local.json`: saved practice task and positions.
- `runs/results.jsonl`: trial notes and rehearsal records.
- `data/pilot/`: service logs and lightweight Station state.

These are ignored by Git. Source files and the default practice settings are
tracked. No private datasets, credentials or model weights are pushed.

## Environment and ports

The app uses the already-installed Python 3.12 environment at
`../norma-core/software/station/examples/elrobot-ik-api/.venv` and Station binary
at `../station/station`; no extra packages or build step are needed.
For a different installation location, set `EMBODIED_ROOT` to that setup folder.

All listeners bind to 127.0.0.1:

| Service | Port |
|---|---|
| Pilot | 8765 |
| Hardware-disabled Station web / TCP | 18889 / 18888 |
| Hardware-disabled IK HTTP/MCP | 18020 |

The launcher refuses to start if a required port is occupied. It does not stop
an existing service. If a service status is unavailable, see `data/pilot/*.log`.

The pilot was launched at the user's request. Automated tests, separate
functional checks and browser testing were left to the user.
