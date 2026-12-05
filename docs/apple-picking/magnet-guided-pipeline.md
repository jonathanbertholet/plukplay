# Picking fruit by magnet position

For “pick the red apples,” the vision model answers **which numbered mounts currently hold red apples?** The controller answers **how does the cup reach one of those mounts, detach the fruit, and carry it to the red basket?** The two components share a mount ID such as `M3`. Fruit can swap mounts between runs.

## What the recording gives us

The bare-tree recording contains eight suction holds in each of three episodes. At 30 Hz, each extracted pose comes from the quietest 90-frame window in its pump-on interval. The CSV stores the measured six-joint sample closest to the window median, its source frame, the joint spread, and an approximate reference-image point. The IDs follow physical locations. Episodes 1 and 2 visit M6 before M5, while episode 0 visits M5 first. [Extracted poses](../../data/clean_set_magnet_map_152304/magnet_contact_poses.csv)

In frame 0 of a separate loaded-tree recording, `apple1_20261203_151325`, the three red apples occupy **M2, M3, and M7**. The orange at M1 is close to the right-hand red apple. Identifying the occupied mount makes that distinction explicit. [Annotated example](../../data/clean_set_magnet_map_152304/magnet_selection.png)

## Prepare the station once per layout

| Step | Work | Output |
| --- | --- | --- |
| 1. Establish the map | Keep the three observations per mount with their episode IDs. Use one coherent recording matched to the physical setup as the reference. Joint differences across episodes can reflect different wrist postures. | Eight mount IDs, reference pixels, six joint angles in degrees per observation, and a setup revision. |
| 2. Establish the camera reference | Mark distinctive fixed features across the printed tree. Align these features in the live image to project the eight IDs onto the current tree. A planar image transform can be estimated from at least four well-spread point pairs. Use the tree outline or extra landmarks to detect a bad fit. | Eight labeled image regions. Fruit protrudes from the board, so classify a region around each mount. |
| 3. Teach the actual pick geometry | Use a loaded-fruit demonstration to recover or teach a clear approach pose, cup orientation, contact at the fruit face, and retreat for each supported mount and fruit geometry. The bare magnet lies behind the fruit. The three-second hold locates the recorded magnet and supplies no measured seal time. | A short approach, contact, and retreat path for each supported pick. |
| 4. Teach the shared route | Record a clear observation pose, a transfer path clear of the tree and basket rims, the release pose above the intended basket, and the return. Bind these to the same robot base, tool, tree, and basket placement. | Shared waypoints and permitted transitions between them. |

If only the camera moves, renew the image alignment. If the tree moves relative to the arm, recover its pose in the robot base frame or re-teach the affected waypoints. If the basket moves, update the drop route. A correctly labeled video overlay alone cannot establish that the saved joint poses still reach their targets.

## Run one instruction

```mermaid
flowchart TD
    A[Instruction and fresh standing-camera frame] --> B[Locate the tree and label M1 through M8]
    B --> C[Classify fruit at each visible mount]
    C --> D{Eligible target?}
    D -->|Yes| E[Select one mount and load its pick path]
    D -->|None and all relevant mounts visible| K[Finish and report]
    D -->|Uncertain| L[Reobserve or report unresolved mounts]
    E --> F[Approach fruit face and engage suction]
    F --> G[Retract and observe the fruit]
    G -->|Selected fruit is attached| H[Carry to basket and release]
    G -->|Miss or uncertain| L
    H --> I[Check deposit and neighboring fruit]
    I -->|Confirmed| J[Update count and return to observation pose]
    I -->|Uncertain| L
    J -->|Requested count reached| K
    J -->|More requested| A
```

1. **Interpret the request.** For “pick the red apples,” select all visible red apples mounted on the tree and use the station's configured red basket. For “pick one red apple,” stop after one confirmed deposit. Explicit destinations require a known drop route.
2. **Take a fresh image and label the tree.** Capture from the observation pose and align the map. Give the vision model the image with IDs beside the mounts, plus the instruction. Limit selection to the tree so apples already in the basket cannot qualify. Return each mount's ID, fruit type, color, and visibility. An occluded mount stays unknown.
3. **Choose one target.** The controller filters the inventory by the request and by the available pick paths. If several qualify, use a repeatable priority such as easiest demonstrated approach. For the example image, the eligible set is `[M2, M3, M7]`. Choose one now and refresh the others after the pick.
4. **Approach and detach.** From measured joint state, follow the route to the selected pre-contact pose. Approach the demonstrated fruit face, engage suction, allow the taught seal interval, and withdraw along the demonstrated path. Advance each phase on measured arm position. LeLab's command acknowledgement records that it processed the request.
5. **Observe before carrying.** Look for two changes together. The selected mount is empty and the matching fruit moves with the retreating cup. A pump-on reading records the command. If the fruit remains on the tree, recover to the observation pose along the known path and reassess. If the fruit's location is unclear, record the uncertainty before further motion.
6. **Deposit and account for the pick.** Carry the fruit along the transfer route, release above the configured basket, and move the cup clear. Compare the basket before and after release to establish that this fruit landed there, including when the basket already contained apples. Check neighboring mounts for displaced fruit. Count the pick only after the deposit is observed.
7. **Repeat or finish.** Acquire a new frame after each deposit. For “all,” finish when every relevant mount is visible and none matches. If a mount stays hidden, report it as unresolved. Record selected IDs, confirmed deposits, unresolved outcomes, and any disturbed fruit.

## What to build, in order

| Deliverable | Reuse | Add |
| --- | --- | --- |
| 1. Image-to-mount selector | Extracted mount pixels, the annotated example, recorded loaded-tree frames, and the standing camera. | Align tree landmarks, draw the eight IDs, classify each mount, and return a structured inventory with frame time and setup revision. This component can already be built from recordings. |
| 2. Mount-to-path lookup | The three recorded contact poses per mount and source trajectories. Review the existing loaded-apple demonstrations for approach, contact, and transfer segments. | Store compatible approach/contact/retreat paths, basket routes, and their setup revision. Teach any missing paths before enabling their mounts. |
| 3. Pick executor | LeLab's arm owner, joint readback, bounded motion, joint limits, pump control, and stop handling. | Put the waypoint sequence inside the owning LeLab workflow. Use fresh state for each transition and suspend on tracking loss or command timeout. The current MCP interface exposes individual steps and snapshots. A full waypoint pick needs an executor. [Station control interface](../../IMECHackathon2026/docs/MCP.md) |
| 4. Outcome tracking and repeat loop | Standing-camera frames from before contact, after retreat, and after release. | Track attachment, basket change, remaining targets, and unresolved mounts. Reacquire the scene between picks. |

## Where a learned motion policy fits

A general vision-language model can select mount IDs immediately from a labeled frame. The first executor can use taught waypoints. The existing ACT checkpoint takes a camera image, six joint angles, and pump state. Its output is six joint targets and a pump command. Its input has no field for the selected mount. [Checkpoint interface](../../data_processing/apple_pick_one/policy_release.py)

To make ACT responsible for the final approach and detachment, mark the selected fruit consistently in both training images and live images, or add an explicit goal input and train with it. Include demonstrations with multiple apples visible and different designated targets in similar scenes. Hand off at the selected pre-contact pose, then return control to the pick sequence once detachment is observed. Target selection, deposit accounting, and the completion rule stay explicit.
