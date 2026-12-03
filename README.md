# Apple Picking — Northstar team workspace

Apple Picking with imec and Wageningen University & Research at the Benelux Robotics Hackathon, 3–4 December 2026. Learn from human demonstrations to pick apples from an artificial tree with a vacuum gripper while leaving pears and oranges in place. [Event description](https://luma.com/hdg4ktrb)

## Start here

Open the [Apple Picking setup and first-run plan](docs/APPLE-PICKING.md). The operator console on the prepared Mac logs phases, vacuum feedback when available, evidence frames, apple deposits, disturbed distractors and cycle time. The event notes mode works without a Jetson.

```bash
./"Start Foundation.command" --event-notes
```

Open [the local console](http://127.0.0.1:8780). The hardware model, control interface and demonstration format need to come from the Apple Picking team. The project keeps the existing ElRobot setup available for practice below.

## Earlier ElRobot rehearsal

On the prepared Mac, double-click **Start Pilot.command**, then open
**http://127.0.0.1:8765**. Preview the default pick-and-place plan, play a
schematic rehearsal and save trial notes. Hardware drivers are disabled.
See [pilot instructions](pilot/README.md) for start/stop details and model limits.

## Open the 3D MuJoCo robot

Double-click **Start MuJoCo.command** for a native ElRobot scene with eight joint
controls, coupled jaws, gravity, a table and an object. It starts paused.
Press **P** to run physics. [Controls and model assumptions](simulation/README.md).

The viewer now supports [local MCP control](simulation/MCP.md).
[Jetson deployment preparation](deploy/README.md) keeps the Mac simulator,
board-side Station/inference, and supplied training GPU separate.

## Earlier ElRobot references

1. Fill in the owners and task in [the team plan](docs/TEAM-PLAN.md).
2. Resolve [the organizer questions](docs/ORGANIZER-QUESTIONS.txt).
3. Copy `config/event.example.json` to `config/event.local.json` and fill in the confirmed configuration.
4. Follow [the first working loop](docs/FIRST-LOOP.md).
5. Copy `runs/TEMPLATE.json` to `runs/001.local.json` for each trial.

The Mac software lives in the parent directory of this workspace. Its setup guide
is `../START-HERE.txt`; launchers are under `../bin/`. Those installations and
large assets are kept outside this small source repository.

## Installed preparation baseline

- NormaCore release `v0.1.0-beta.11`, commit `79fd92587f388a1089568a636f767cef549def25`.
- Station desktop app and CLI, dataset export tools, ElRobot IK HTTP/MCP service.
- Isolated Python 3.12 environments for IK, teleop, NormaCore SmolVLA and LeRobot 0.7.0.
- Public SmolVLA model assets cached on the Mac.

Use the organizers' tested versions/configuration if they differ.
The upstream NormaCore SmolVLA example uses six-dimensional SO-101 observations
and actions, two image keys, and default motor IDs 1–6. The ElRobot follower has
7+1 degrees of freedom. Confirm the adapter, motor order and camera mapping first.
NormaCore's trainer requires NVIDIA CUDA; use the GPU supplied for the challenge.
Its custom Parquet files are not native LeRobotDataset files without conversion.

Keep datasets, videos, credentials and model weights out of Git. The supplied
`.gitignore` covers the default local paths. Coordinate with teammates before
changing calibration, camera placement or the dataset schema.

## References

- [NormaCore release](https://github.com/norma-core/norma-core/releases/tag/v0.1.0-beta.11)
- [Station](https://github.com/norma-core/norma-core/tree/main/software/station/bin/station)
- [ElRobot IK operating guide](https://github.com/norma-core/norma-core/blob/main/software/station/examples/elrobot-ik-api/AGENTS.md)
- [Teleoperation](https://github.com/norma-core/norma-core/tree/main/software/station/examples/st3215-remote-teleop-py)
- [Dataset export](https://github.com/norma-core/norma-core/tree/main/docs/datasets/export-parquet)
- [LeRobot imitation learning](https://huggingface.co/docs/lerobot/il_robots)
- [Partner hackathon guide](https://huggingface.co/spaces/nikodembartnik/LeRobot_Hackathon_Guide)
