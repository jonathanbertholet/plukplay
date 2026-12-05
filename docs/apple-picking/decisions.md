# Apple Picking decisions and open questions

Use this page to keep implementation choices separate from organizer requirements. Assign an owner to each unresolved item and capture the answer where it affects the workflow.

## Confirmed from the supplied materials

- Challenge 2 is apple picking from demonstrations, leaving pears and oranges in place.
- The robot is MechArm270 M5 with a suction pump and OAK-D Lite camera.
- The supplied stack is customized LeLab, LeRobot v0.6.0, and a dedicated MechArm adapter.
- The organizer specifies a Security Supervisor and Robot Controller, session inventory counts, and mentor verification at session end.

These replace the earlier Northstar assumption that the challenge's robot and software were unknown. See the [source index](sources.md).

## Proposed working choices

| Choice | Reason | Status |
| --- | --- | --- |
| Use the supplied LeLab and MechArm path | It matches the actual challenge materials | Proposed baseline |
| Begin with keyboard demonstrations | Existing documented route; hand guiding releases the arm | Proposed; team chooses operating mode |
| Start with ACT | Offered by LeLab and suggested by the station README | Proposed; compute and data still to establish |
| Fix scene and camera for the first complete loop | Makes failures easier to explain | Proposed; subject to challenge rules |
| Add variation and distractors before optimizing speed | Selective apple picking is part of the mission | Proposed development order |
| Keep data local initially | Avoids making upload and access choices during first collection | Proposed; confirm transfer needs |
| Use the Northstar console for manual notes if useful | Reuses phase and outcome fields without assuming an integration | Optional |

No choice above records a successful deployment or a completed policy run.

## Questions for mentors and the team

| Priority | Question | Owner | Where to record the answer |
| --- | --- | --- | --- |
| Before scoring results | What counts as a successful pick, a disturbed distractor, and an allowed retry? How are time and assistance scored? | TBD | Workflow and attempt protocol |
| Before changing the scene | Which tree, fruit, camera, box, and start-pose changes are allowed? What will the final layout be? | TBD | Station record and evaluation layouts |
| Before autonomous motion | What exact stop, power-removal, arm-support, homing, and restart procedure applies to this station? | TBD | Station record and operating reference |
| Before committing to a laptop | Which laptop or controller will own USB and inference? Is this Mac supported by mentors or should we use the documented Ubuntu route? | TBD | Station record |
| Before training | Is training compute supplied? Which account, quota, environment, transfer method, and checkpoint retrieval path should we use? | TBD | Station record; credentials stay outside Git |
| Before rollout | Which dataset settings and baseline checkpoint or training configuration do mentors recommend for this MechArm bundle? | TBD | Learning configuration |
| Before planning closed-loop suction | Is any physical vacuum or seal sensor available? The local pump API reports commanded state only. | TBD | Station record and data contract |
| Before data transfer | May demonstrations, images, and checkpoints be uploaded or shared, and with whom? | TBD | Dataset handoff notes |
| Before final presentation | What are the session boundaries, final demo deadline, presentation format, and required deliverables? | TBD | Team plan |

## Decision log

| Date | Decision or finding | Basis | Follow-up |
| --- | --- | --- | --- |
| 2026-12-03 | Use the MechArm challenge description as the project reference | Supplied slides, attendee guide, README, and local adapter | Fill actual station details and owners |
| 2026-12-03 | Keep ElRobot rehearsal and Jetson preparation separate | Different robot, control path, and data assumptions | Avoid applying the eight-DoF example configuration to MechArm |
| 2026-12-03 | Record Esc as a stop request, without assuming physical homing | Current UI and cleanup source differ from the slides' wording | Mentor confirms deployed behavior |

For a new decision, record the date, owner, choice, reason, affected setup or dataset revision, and what evidence would justify revisiting it.
