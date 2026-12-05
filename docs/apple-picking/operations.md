# Apple Picking operating reference

The Robot Controller and Security Supervisor use this reference alongside mentor guidance. The supplied software is experimental on real hardware. Keep the robot's physical power switch within reach; a software stop cannot remove power.

## Safety during operation

The challenge slides specify these precautions on [page 6](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf):

- Support the arm before releasing servos, entering hand-guiding mode, or unplugging. It can fall under its own weight.
- Clear the motion area and the space above the arm. Policy rollout may begin by moving to all-zero joint angles.
- Expect a held object to fall when the pump is turned off on connect, stop, or exit. Use a safe landing surface.
- Keep people outside the active workspace and supervise autonomous motion.
- If the arm, pump, or software behaves unexpectedly, remove power and call a mentor, following the station's physical procedure.
- Treat a blocked arm or pose drift as a fault. Increasing force or speed is not the remedy.
- Keep LeLab local at `http://localhost:8000`; do not expose port 8000 to the network.

The two operating roles coordinate arm support and power removal. Do not reach into moving machinery to catch it; agree on the mentor-approved response before operation.

## Teleoperation controls

The default controls are described in the [station README](../../IMECHackathon2026/README.md) and [slides, page 14](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf). Custom browser key mapping may replace WASDQE.

| Control | Meaning |
| --- | --- |
| W/S, A/D, Q/E | End-effector translation, or rotation in orientation mode |
| R | Switch between position and orientation modes |
| 1–6, then +/− | Select and step one joint |
| Z/X | Decrease or increase step scale |
| P | Toggle the suction pump |
| Esc | Request software stop and leave the teleoperation session |
| Release all | Release servo torque; support the arm first |
| Enforce all | Hold the current pose with servo torque |

Default increments are 5 mm translation in the base frame, 3° rotation about a base-frame axis, and 1° joint motion. Identify the selected mode and step scale before using keys. Avoid accumulating commands when the motion or display is uncertain.

### Stop and home discrepancy

The slides and README describe Esc as “stop and return home.” In the current [teleoperation UI source](../../IMECHackathon2026/lelab/frontend/src/pages/MechArmTeleoperation.tsx), Esc calls the stop endpoint and navigates to the landing page. The [worker cleanup](../../IMECHackathon2026/lelab/lelab/teleoperate.py) requests stop, pump off, and disconnect; it does not command a home pose. The UI's “Return home” button also navigates to the dashboard.

Use **Esc as a software stop request**. Do not assume it physically homes the arm. Autonomous rollout has a separate all-zero homing option. Confirm the behavior of the deployed build with the mentor; this distinction comes from source review, not a new hardware result.

## Recording controls

| Control | Meaning |
| --- | --- |
| Space or right arrow | End the episode, or skip the reset period |
| Left arrow | Discard and re-record the current episode |
| Esc | Stop recording while retaining saved episodes |

Have the full reset finished before the next episode begins. Keep reset handling consistent across demonstrations.

## Failure diagnosis

Log the first failed phase rather than only “did not pick.” These are investigation prompts for the team, not automatic recovery commands.

| Observation | First place to look |
| --- | --- |
| Robot will not communicate | Robot still on Connect test with Atom: ok, correct serial device, permissions, no competing owner |
| Camera missing | Platform bridge, USB data cable, permissions, actual camera device; index 9 is Linux-specific |
| Wrong fruit or no target selection | Camera framing, demonstration coverage, target and distractor layouts |
| Misses apple during approach | Scene revision, start pose, camera movement, physical tool orientation |
| Cup touches but apple does not attach | Mentor-approved pump wiring and tube/cup condition; commanded pump state alone cannot establish a seal |
| Apple does not detach | Attachment method, contact geometry, and permitted detachment motion; ask the mentor before applying more force |
| Apple falls while carrying | Contact and seal quality, path, tube interference, pump transitions |
| Apple reaches box but stays on cup | Recorded pump-off action and release timing |
| Serial stalls or tracking fault | Stop and involve the mentor; preserve error and configuration rather than increasing command rate |
| Checkpoint incompatible | Six-joint-plus-pump action shape, robot type, image keys, and recording configuration |

If an MCP command times out, the outcome is uncertain. Observe before deciding the next action; do not automatically repeat motion. MCP acknowledgment means the command was processed, not that the physical goal was reached. [MCP guide](../../IMECHackathon2026/docs/MCP.md)

## Session shutdown

1. End the active recording, teleoperation, or rollout through its owning interface. Account for the pump-off release of any held object.
2. Coordinate arm support and power removal between the supervisor and controller, following the mentor's procedure.
3. Stop LeLab with Ctrl+C in its terminal. Stop any separately running camera bridge and notes console as appropriate.
4. Save the station revision, dataset and checkpoint references, attempt notes, and remaining issue.
5. Count the inventory together and have a mentor verify the session end. Store the arm and accessories as directed.
