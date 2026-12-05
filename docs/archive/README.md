# Project archive

Browse the sections below by engineering topic or approach. The [changelog](../../RELEASE_NOTES.md) tells the story in date order. The [source inventory](../SOURCE-INVENTORY.md) records each component’s location and revision.

## By topic

| Topic | Start here |
| --- | --- |
| Challenge and team workflow | [Challenge guide](../apple-picking/README.md), [team workflow](../apple-picking/workflow.md), [decisions](../apple-picking/decisions.md) |
| Physical station, camera, and board registration | [Station software and system boundaries](../apple-picking/software.md), [LeLab bundle](../../IMECHackathon2026/README.md), [recorded magnet holds](../../patches/lelab-tree-boundary/magnet-contact-poses.csv) |
| MCP and deployment | [LeLab MCP](../../IMECHackathon2026/docs/MCP.md), [operator and simulator sources](../SOURCE-INVENTORY.md#local-source-map), [Jetson notes](../../deploy/README.md) |
| Demonstrations and data lineage | [Recording and learning guide](../apple-picking/learning.md), [dataset versions and splits](../../RELEASE_NOTES.md#3-december--real-demonstrations-review-tools-and-dataset-publications) |
| Model imports and local runs | [LeLab model and run logs](lelab/README.md). Start here for import records, runtime startup, errors, cancellations, and hardware or preview evidence. |
| Digital twin, dashboard, and replays | [Digital twin evidence](digital-twin/README.md), [ACT handoff](../apple-picking/act-handoff.md). Start here for reconstruction, simulated suites, and outcome criteria. |
| Release provenance | [Draft guard patch](../../patches/lelab-tree-boundary/README.md), [pinned organizer revision](https://github.com/ArnavG07/IMECHackathon2026/tree/9f1ea824a9f17a9dd7af124c19d3fc14053f2c72), [model revision and artifact index](../../RELEASE_NOTES.md#release-and-evidence-index) |

## By approach

| Approach | What to look for |
| --- | --- |
| ElRobot and NormaCore rehearsal | Early model preview, waypoint checks, disabled-hardware runs, and the original station environment. [Rehearsal pilot](../../pilot/README.md) · [Early timeline](../../RELEASE_NOTES.md#initial-context-and-elrobot-preparation) |
| Magnet-guided and scripted harvest | The eight-mount map, target selection from RGB, inverse-kinematics waypoints, and scripted teacher baselines. [Magnet-guided pipeline](../apple-picking/magnet-guided-pipeline.md) · [Scripted harvest history](../../RELEASE_NOTES.md#3-december--scripted-harvest-and-scene-coverage) |
| Direct ACT and SmolVLA | Checkpoint import, compatibility fixes, and recorded startup or rollout evidence by attempt. [LeLab model and run logs](lelab/README.md) · [Checkpoint history](../../RELEASE_NOTES.md#3-december--recording-and-checkpoint-compatibility-fixes) |
| Waypoint ACT and sim-to-real | Corrective demonstrations, measured contact criteria, Stage 1–4 simulation, placement tolerance, and read-only physical predictions. [ACT handoff](../apple-picking/act-handoff.md) · [Digital twin evidence](digital-twin/README.md) |
| Image and dataset experiments | RGB detection, camera-profile fitting, rejected background augmentation, real clips, and synthetic scale-up. [Perception and data timeline](../../RELEASE_NOTES.md#mecharm-digital-twin-perception-and-data) |

## Read the evidence in context

A LeLab job entry can establish that a checkpoint was imported. Runtime logs can establish startup, preview, a command, or a failure, depending on the recorded event. A scored physical pick requires independent evidence of contact and deposit. The simulation dashboard reports outcomes under simulator conditions. The 4 December 00:56 changelog snapshot records progress at the time, including the 49/49 paired development rerun. Later confirmation results and the broader attempt history are indexed in the [digital twin evidence](digital-twin/README.md).

This first archive import includes the customized station. Historical references to working-tree-only simulator, data-processing, plugin, and experiment files identify their original locations. The source inventory records which of those materials are still pending consolidation. [Source inventory](../SOURCE-INVENTORY.md)
