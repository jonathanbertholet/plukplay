# Plukplay

Plukplay is the source and experiment archive for the apple-picking challenge at the Benelux Robotics Hackathon, 3–4 December 2026. The task was to teach a MechArm270 M5 with a suction cup to collect apples from an artificial tree while leaving pears and oranges in place. The project began with an ElRobot rehearsal and then moved to the imec and Wageningen University & Research station. [Event description](https://luma.com/hdg4ktrb)

## Browse the project

| Topic | Where to start |
| --- | --- |
| Station hardware and software | [Customized LeLab station](IMECHackathon2026/README.md), [station MCP tools](IMECHackathon2026/docs/MCP.md), [operation and learning guides](docs/apple-picking/README.md) |
| Approaches and experiments | [Archive by topic and approach](docs/archive/README.md), [LeLab model and run logs](docs/archive/lelab/README.md), [digital twin and dashboard evidence](docs/archive/digital-twin/README.md) |
| Chronology and source provenance | [Project changelog](RELEASE_NOTES.md), [source inventory](docs/SOURCE-INVENTORY.md), [tree-boundary draft PR](https://github.com/jonathanbertholet/plukplay/pull/1) |
| Early ElRobot rehearsal | [Rehearsal pilot](pilot/README.md), [ElRobot MuJoCo simulator](simulation/README.md), [simulator MCP](simulation/MCP.md), [Jetson preparation](deploy/README.md) |

## What the archive records

The physical station work covers guided demonstrations, model import and startup, hardware readback and guard behavior. Consult the LeLab log index for each run’s observed outcome. The digital twin work covers scripted harvesting, ACT development, and staged MuJoCo qualification. One frozen simulation controller completed **270/270 confirmation cases with 382 deposits**, within a broader history of **840 attempts and 63 failures**. See the [confirmation handoff](docs/apple-picking/act-handoff.md#four-stage-reliability-campaign--december-4) and the [dashboard evidence index](docs/archive/digital-twin/README.md).

The station import preserves the organizer’s revision and the original draft patch in Git history. The [pinned standalone twin](https://github.com/jonathanbertholet/northstar-mecharm-twin/tree/1b292740da0ce98d009a14c47ac7480cf5f380ae) supplies the cross-platform viewer and scripted harvest package while the later simulator, training, and evaluation code awaits consolidation. The [source inventory](docs/SOURCE-INVENTORY.md) identifies which records are in Git and where the remaining source and artifacts were kept.
