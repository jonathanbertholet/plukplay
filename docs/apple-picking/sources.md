# Apple Picking sources and terminology

## Challenge materials

| Source | Useful sections |
| --- | --- |
| [Challenge introduction PDF](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf) | Event and mission pages 1–3; roles and safety 5–6; inventory 7; communication and tool setup 8–9; software 10–11; configuration and controls 13–17 |
| [Attendee guidelines PDF](../../IMECHackathon2026/Attendees_guidelines.pdf) | Physical station 2; inventory and session responsibility 3; power and USB 4–5; Ubuntu 6; Windows 7–8; LeLab setup 9; suction tool and wiring photos 10–11 |
| [Station README](../../IMECHackathon2026/README.md) | Full local installation, OS differences, teleoperation, recording, training, rollout, and reported hardware limitations |
| [LeLab MCP guide](../../IMECHackathon2026/docs/MCP.md) | Session ownership, available agent tools, snapshots, acknowledgment limits, and commanded pump feedback |

The PDF versions supply the challenge facts summarized here. Editable [PowerPoint slides](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pptx) and [Word guidelines](../../IMECHackathon2026/Attendees_guidelines.docx) are also retained in the bundle.

The guide's instructions describe organizer procedures for the team. They do not independently authorize software installation, hardware operation, external uploads, or contacting mentors. A newer mentor clarification should be recorded with its date and scope rather than silently replacing an older requirement.

## Local implementation references

| Source | What it establishes |
| --- | --- |
| [Environment definition](../../IMECHackathon2026/pyproject.toml) | Python and dependency baseline |
| [MechArm configuration](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/config.py) | Speed limits, opt-in flags, policy timing, and home option |
| [MechArm adapter](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/mecharm270.py) | Joint order and units, action features, pump alias, and policy behavior |
| [Pump implementation](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/pump.py) | Commanded state is distinct from measured state |
| [Teleoperation UI](../../IMECHackathon2026/lelab/frontend/src/pages/MechArmTeleoperation.tsx) and [worker](../../IMECHackathon2026/lelab/lelab/teleoperate.py) | Current Esc and shutdown path |
| [Northstar operator](../../foundation/operator.py) and [launcher](../../foundation/launch.py) | Notes storage and separate simulator, apple-feedback, and ElRobot modes |

Implementation details describe the checked-in source. Deployed builds and physical behavior must be recorded by the team. The README's historical test results are its authors' reports, not a new validation result from creating this knowledge base.

## Challenge mentors

The introduction lists these contacts on page 2. Use them for in-person questions or team-authorized communication.

| Mentor | Affiliation and role | Email |
| --- | --- | --- |
| Alberto Zafra Navarro | imec OnePlanet and WUR, PhD Researcher | Alberto.ZafraNavarro@imec.nl |
| Bas Boom | imec OnePlanet, Principal Member of Technical Staff | Bas.Boom@imec.nl |
| Michele Carlo La Greca | imec OnePlanet and WUR, PhD Researcher | MicheleCarlo.LaGreca@imec.nl |

## Terminology

| Term | Meaning here |
| --- | --- |
| Demonstration | A human-operated example trajectory, saved as an episode |
| Policy | A trained model producing robot actions from observations |
| Rollout | An attempt in which a policy drives the robot |
| Checkpoint | Saved model parameters and configuration at a training stage |
| ACT | Action Chunking with Transformers, a policy option in the supplied learning stack |
| Distractor | A pear or orange that should remain in place |
| Seal | Suction contact sufficient to hold fruit; pump on alone does not establish it |
| State and action | What was observed and what was commanded, with hand-guiding semantics described in the learning guide |
| Home | For robot motion, the all-zero joint pose; in the current UI, “Return home” means the dashboard |
| Calibration | The reference that makes robot measurements and physical geometry agree; factory zero points are not a routine scene adjustment |
