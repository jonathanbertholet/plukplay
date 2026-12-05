# Apple Picking team workflow

Build one complete learning loop before enlarging the task. Keep a working baseline, record the configuration behind every result, and use the earliest failed picking phase to choose the next change.

## Roles

The challenge slides specify **Security Supervisor** and **Robot Controller**. Assign both before operating the arm. The additional roles below are proposed work assignments; one person may combine desk roles, while physical operation still needs the required safety coverage. [Slides, page 5](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf)

| Responsibility | Owner | Deliverable |
| --- | --- | --- |
| Security Supervisor | TBD | Clear workspace, reachable power switch, arm support during release and unplugging |
| Robot Controller | TBD | Controlled operation, repeatable demonstration, coordinated shutdown |
| Dataset and training | TBD | Curated dataset revision, training configuration, checkpoint handoff |
| Software and integration | TBD | Recorded environment, camera and robot mapping, reproducible launch instructions |
| Results and presentation | TBD | Complete attempt notes, supported claims, demo evidence, final explanation |

Only one workflow owns the robot at a time. Announce the switch between teleoperation, recording, and policy rollout. End the owning session before handing control to another person or client.

## Session routine

At the start, count the inventory in pairs, identify the two operating roles, and agree on the day's smallest useful outcome. Review the station record and note changes since the previous session. Resolve any assembly, calibration, or stop-procedure uncertainty with a mentor before movement.

Work in a short cycle:

1. State the behavior to improve and the expected observation.
2. Save the baseline configuration and identify the dataset or checkpoint.
3. Make one change, with the controller and supervisor coordinating any physical operation.
4. The team observes the attempt and records the outcome, human assistance, and first failed phase.
5. Keep the change, revise it, or return to the baseline. Record the reason.

At a handoff, say who owns the arm, whether a session is active, whether the pump may be holding fruit, which setup revision is in use, and what the next person should do. At session end, follow [shutdown](operations.md), save the useful records, count materials again, and obtain the mentor's inventory handover.

## Proposed milestone order

| Milestone | Work product | Ready to move on when |
| --- | --- | --- |
| Station identified | Named owners, inventory, station record | The team has recorded its actual physical and software setup |
| Complete demonstration | One apple transported from tree to destination | The team can explain the complete sequence and find its saved episode |
| Usable dataset | Reviewed demonstrations with consistent schema | The team has kept usable episodes and separated evaluation placements |
| Baseline policy | First compatible checkpoint | Its dataset, configuration, camera mapping, and action shape are recorded |
| Supervised learned pick | Attempt record with actual outcome | Success or the first failed phase is understood |
| Selective picking | Attempts across agreed apple and distractor layouts | Results show what the policy does with pears and oranges nearby |
| Final demo | Frozen configuration and evidence | Claims match the recorded behavior and allowed assistance |

The suggested first policy is ACT through LeLab because it is already offered by the supplied stack. Keep the first environment and scene simple. Switching policy families, adding a detector, or building a depth-based controller is a later choice tied to an observed problem and available time.

## Proposed division of parallel work

While the controller and supervisor collect demonstrations, a teammate can curate completed episodes or prepare the presentation away from the robot. Training can use a copied, identified dataset revision on separate compute. Avoid editing an in-use dataset or running training and recording on an overloaded laptop without agreeing on resources.

Camera moves, calibration changes, tool remounting, and action-schema changes affect everyone. Announce them, update the station record, and identify the recordings and checkpoints that belong to the previous setup.

## Define an attempt consistently

For internal comparison, propose a successful attempt as an apple detached from the tree and deposited in the agreed box, with no pear or orange disturbed and no unreported human intervention. Have the mentor confirm the official meaning of disturbance, allowed assistance, retry limits, and start and stop conditions before using this as an official score.

The [attempt template](templates/attempt.md) captures deposit, distractor disturbance, cycle time, interventions, and first failed phase. Keep failures and blocked attempts in the results log as well as successes. Do not select only the best video when reporting success rate.

## Final presentation

Explain the task, station, demonstrations, learning method, and achieved behavior. Show the real setup and distinguish a human demonstration from an autonomous policy attempt. Include the number and conditions of attempts, assistance used, distractor behavior, and remaining failure modes. Freeze the demo configuration before the final presentation and keep its last working checkpoint available.
