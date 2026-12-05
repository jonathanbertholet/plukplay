# Apple Picking project knowledge base

Teach the MechArm270 M5 to pick apples from an artificial tree using human demonstrations, deposit the apples in a collection box, and leave pears and oranges in place. This is Northstar's working guide for Challenge 2, organized by imec and Wageningen University & Research at the Benelux Robotics Hackathon, 3–4 December 2026, High Tech Campus 31, Eindhoven. [Challenge slides, pages 1 and 3](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf)

Our immediate objective is one complete, recorded apple pick through the supplied software, followed by a learned version of that behavior. The proposed development order is **a reliable single pick, then varied placements and distractors, then efficiency**. The official scoring, assistance rules, and evaluation layout still need a mentor's confirmation.

## Find what you need

| Guide | Use it for |
| --- | --- |
| [Equipment and physical setup](equipment.md) | Inventory, assembly references, power, USB, and camera placement |
| [Software and system boundaries](software.md) | Laptop setup, platform differences, architecture, and existing Northstar tools |
| [Team workflow](workflow.md) | Roles, session routine, handoffs, and development milestones |
| [Demonstrations and training](learning.md) | What to record, dataset consistency, baseline policy, and supervised rollout |
| [Operating reference](operations.md) | Controls, stop behavior, failure diagnosis, and session shutdown |
| [Decisions and open questions](decisions.md) | Proposed choices, unanswered organizer questions, and a decision log |
| [Sources and terminology](sources.md) | Original documents, useful page references, mentors, and technical definitions |
| [Station record](templates/station.md) | Copy once per station and record the actual configuration |
| [Session inventory](templates/inventory.md) | Copy for start and end counts with initials |
| [Attempt record](templates/attempt.md) | Copy for each demonstration or policy attempt |

## Confirmed challenge baseline

| Area | Supplied baseline |
| --- | --- |
| Robot | Elephant Robotics MechArm270 M5, six joints |
| Tool | Suction cup and vacuum pump |
| Vision | OAK-D Lite, used by this workflow as an RGB webcam |
| Scene | Artificial tree, apples, pear and orange distractors, collection boxes, grid, and base plate |
| Operator interface | Customized LeLab, local interface at `http://localhost:8000` |
| Learning stack | LeRobot **v0.6.0**, dedicated `mecharm270` adapter, Python **3.12** |
| Recorded state and action | Six joint angles plus the pump channel when enabled, alongside camera images |

Sources: [challenge slides, pages 3, 7, and 15](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf), [station README](../../IMECHackathon2026/README.md), and [dependency definition](../../IMECHackathon2026/pyproject.toml).

## Start the project

1. Assign a Security Supervisor and Robot Controller. Count the station inventory together and record the station number.
2. Read the [physical setup](equipment.md) and [operating reference](operations.md). The supervisor supports the arm before servo release or unplugging; the controller handles the controls and power.
3. Use the complete supplied `IMECHackathon2026` bundle and its own environment. Follow [software setup](software.md), then open the local interface yourself.
4. Fill in the [station record](templates/station.md): actual serial port, camera name and device, calibration, scene layout, and dataset location.
5. Follow the [learning loop](learning.md) from one complete demonstration to a baseline policy. Keep the [attempt record](templates/attempt.md) with the matching dataset, configuration, and checkpoint.

The software stop is not an emergency stop. Releasing servos can make the arm fall, and stopping can release a held apple. The challenge's operating precautions are collected in [Operating reference](operations.md).

## Project status and scope

The challenge materials and local code establish the intended setup. Actual station inventory, laptop readiness, camera operation, team assignments, GPU access, demonstration quality, and picking performance remain to be recorded by the team. No attempt has been entered as a successful run in this knowledge base.

Use the MechArm and LeLab route for this challenge. Northstar's ElRobot, NormaCore Station, MuJoCo, and Jetson preparation is earlier work with different hardware and data assumptions. The optional Northstar notes console can log apple-picking attempts, but it does not control or automatically observe this LeLab station.

“Confirmed challenge baseline” describes the supplied materials. “Proposed” sections are working choices for the team. Open questions remain in [Decisions](decisions.md). Event instructions are included as reference for the team; they are separate from the user's request to build this knowledge base.

Updated: 3 December 2026.
