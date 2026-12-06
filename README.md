# Plukplay

Plukplay brings together the source, experiments, and engineering history of our apple-picking robot at the Benelux Robotics Hackathon. We moved from an ElRobot rehearsal to the imec and Wageningen University & Research challenge, where a MechArm270 had to harvest apples with suction while leaving pears and oranges in place. [Event description](https://luma.com/hdg4ktrb)

## Explore the project

| Topic | What you’ll find |
| --- | --- |
| [Experiments](experiments/README.md) | The SAM and RGB methods, magnet coordinates, scripted twin, SmolVLA, and ACT variants, with outcomes and evidence for each. |
| [Project timeline](CHANGELOG.md) | The challenge pivot, LeLab MCP integration, how the twin was built, the experiments we ran, and what changed after failures. |
| [Project chats](docs/project-chats.md) | Discussion takeaways by approach, with links to the code, evidence, and decisions they informed. |
| [Digital twin and simulation](docs/digital-twin/README.md) | How station photos and camera footage became a MuJoCo model, how we improved suction and movement, and the dashboard evidence for 840 attempts. |
| [Models and physical runs](docs/lelab-runs/README.md) | Checkpoints loaded into LeLab, model revisions, event extracts, failures, and physical control-loop and motion evidence. |
| [Station and workflows](docs/apple-picking/README.md) | Hardware, camera and board setup, operator workflow, demonstrations, training, and handoff. |
| [Project guide and source provenance](docs/README.md) | Navigation by engineering topic, with links to the source inventory and release history. |

The frozen controller completed **270/270 MuJoCo confirmation cases with 382 deposits**, within a broader history of **840 attempts and 63 failures**. The physical recordings show **10 hand-guided apple deposits**. The Mac LeLab logs record ACT and SmolVLA control loops and an encoder-confirmed M6 step. The operator reported a high hands-off success rate for three-location ACT. The saved logs leave the exact physical success rate unquantified. [Three-location ACT runs](docs/lelab-runs/three-location-act.md) [Simulation evidence](docs/digital-twin/README.md) · [Physical video evidence](docs/lelab-runs/physical-evidence.md) · [LeLab run records](docs/lelab-runs/README.md)

## How MCP helped

We built two Model Context Protocol (MCP) adapters so Codex could inspect a running simulator or robot station directly. That gave us access to joint readings, camera frames, and run status during debugging. [Workspace MCP configuration](mcp.json)

- **MuJoCo rehearsal.** In the ElRobot viewer, Codex could read joint state, pause or step physics, reset the scene, and capture a frame from the same paused run. The later MechArm twin used its own Python viewer and rollout scripts. [ElRobot MCP guide](simulation/MCP.md) · [MechArm twin guide](simulation/mecharm/README.md)
- **Physical LeLab station.** Codex could read measured joint angles, request a camera frame, and check recording or training status through LeLab, which kept ownership of the robot connection. The read-only `stage4_preview` tool let us inspect proposed approach commands using paired camera and joint data. Two held-out physical clips produced approach predictions with zero hardware writes. [LeLab MCP guide](station/docs/MCP.md) · [Saved preview results](experiments/front_pick/evidence/physical-shadow.json)

## Source code

| Directory | What it contains |
| --- | --- |
| [`station/`](station/README.md) | Customized LeLab, the MechArm adapter, physical station MCP, and the [organizer revision and guard patch](station/UPSTREAM.md). |
| [`simulation/`](simulation/) | The ElRobot rehearsal scene and MCP, plus the [MechArm twin, scripted harvest and replay tools](simulation/mecharm/README.md). |
| [`experiments/`](experiments/README.md) | Perception, magnet-guided control, single-apple data and direct ACT, and waypoint ACT source with dataset links, logs and results. |
| [`tools/`](tools/) | [Launchers](tools/launchers/), the [operator console](tools/foundation/), the [ElRobot pilot](tools/pilot/README.md), and [Jetson setup](tools/jetson/README.md). |
| [`config/`](config/) | Example configuration for the original event workflow. |

The [source inventory](docs/source-inventory.md) records the exact upstream revisions, lists the code and evidence still held in the original workspace, and links the [standalone MechArm twin](https://github.com/jonathanbertholet/northstar-mecharm-twin/tree/1b292740da0ce98d009a14c47ac7480cf5f380ae).
