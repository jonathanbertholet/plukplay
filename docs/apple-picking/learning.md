# Apple Picking demonstrations and training

The learning loop is demonstration, review, training, and a supervised policy attempt. Maintain the same robot, tool, camera meaning, and task definition throughout that loop.

## Describe the task

Suggested task text:

> Pick an apple from the artificial tree and place it in the collection box. Leave pears and oranges in place.

Use a complete episode with a repeatable start and destination. The working phases are **perception → approach → seal → detach → carry → release**. These phase labels help explain failures; the supplied baseline records images, joint state, actions, and the pump rather than separate phase labels.

For the first development loop, use a reachable apple and a consistent view, within the mentor's rules. Later vary apple location and distractor arrangement deliberately. Keep evaluation placements apart from the examples used to train or tune the policy.

## Record demonstrations in LeLab

In the local interface, choose **Dataset → Create new dataset**, the saved MechArm, task text, cameras, episode count, and episode and reset durations. Use a local identity such as `local/apple_picking_v001` if the team is keeping data local.

The bundle provides two movement modes:

| Mode | Arm behavior | Action recorded |
| --- | --- | --- |
| Keyboard teleoperation | Servos hold the arm while the controller drives it | Commanded joint target |
| Hand guiding | Servos release; the supervisor must already support the arm | Measured joint position |

The pump is controlled during recording as well. Choose and record the demonstration mode; changing how actions are produced is a meaningful dataset change. The station README describes hand-guided recording as not yet validated on hardware. Proposed starting choice: keyboard teleoperation, with the team performing the physical operation.

For each retained episode, show the full task, including contact, detachment, transport, and release. Avoid retaining episodes with camera loss, wrong fruit, unintended collisions, incomplete release, or reset movements mixed into the task. Keep the outcome of discarded attempts in notes even when their trajectories are excluded from training.

## Data contract

| Field | Meaning in this bundle |
| --- | --- |
| `observation.state` | Six measured joint angles, with pump command when enabled |
| `action` | Six commanded joint targets in teleoperation, or measured joints in hand guiding, with pump command when enabled |
| Joint order | `joint1.pos` through `joint6.pos`, in degrees |
| Pump | Seventh value when enabled; recorded as commanded on or off |
| Camera | Configured image stream under its stable camera name |
| Task and episode metadata | Task description and episode boundaries supplied by the recorder |

The adapter exposes the pump as `pump` during recording and `pump.pos` in policy-control mode, keeping it in the same vector position. A policy for suction picking must match the six joints plus pump. Checkpoints for other robot geometries or a different action shape are incompatible with this setup.

The pump channel is **not measured vacuum pressure or proof of a seal**. Judge attachment from the observed fruit behavior unless the team adds and records an actual sensor. Leave pressure and seal measurements unknown when unavailable. Sources: [recording guide](../../IMECHackathon2026/README.md), [adapter](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/mecharm270.py), and [pump state implementation](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/pump.py).

## Review before scaling collection

The team should review its first saved episode before collecting a batch. Look for a complete pick, readable camera frames, correct episode boundaries, the expected seven-value state and action with pump enabled, and pump transitions at the intended moments. Record actual image keys, frame rate, and dataset path.

Keep the camera view, resolution, name, starting pose, and destination stable within a dataset revision. New viewpoints and target positions should add intentional coverage. A fixed demonstration count does not guarantee a useful policy; let observed failure modes guide further collection.

## Proposed baseline training

Use **ACT** through LeLab's **Training** page for the first baseline. Select the curated dataset and the agreed compute device. The bundle offers CUDA on compatible NVIDIA hardware; the Mac README describes MPS or CPU as alternatives with policy-dependent support. Confirm the real training machine and its available device before planning around GPU speed.

Record the policy type, dataset revision and episode selection, software versions, camera mapping, steps, batch size, seed if set, output path, and checkpoint. Keep the first run small enough to expose setup problems before investing most of the event time. The existing README's training numbers are examples, not challenge requirements or promised convergence settings.

Keep the last working checkpoint separate from the next experiment. A lower training loss alone does not establish successful picking. If moving training to another machine, use a compatible environment and hand back the exact checkpoint together with its configuration and dataset reference.

## Supervised rollout

The controller selects the checkpoint through **Jobs → Run on robot**, chooses the saved MechArm, and binds the camera names used in training. The supervisor confirms the workspace is clear and understands whether all-zero homing is enabled; the rollout dialog enables homing by default according to the README.

The local adapter clips joint targets, limits policy steps relative to measured joints, and throttles commands with a default 0.3-second interval. These software limits do not establish safe reachability for the physical scene or replace supervision. [Adapter configuration](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/config.py)

Record the attempt using the agreed scene and [attempt template](templates/attempt.md). Compare learned picks on placements kept apart from training. Include dropped fruit, wrong-fruit attempts, timeouts, resets, and assistance in the results. Use the earliest failed phase to decide whether the next action is a better demonstration, a setup correction, a training change, or a smaller task.
