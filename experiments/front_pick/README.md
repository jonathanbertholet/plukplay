# Front-pick ACT experiment

This experiment compares real-only and mixed-source ACT on the MechArm270 twin. Each pick starts with one apple selected in the standing camera. The learned policy commands the approach, pump, retreat, transport and release. A shared supervisor handles the return to the observation pose after the first verified deposit.

The [local dashboard](http://127.0.0.1:8794/) shows completed exports, training curves, validation and final test outcomes, and playable camera recordings. Start it with `python3 experiments/front_pick/dashboard.py` from the workspace. It reads the experiment directory every five seconds and binds to loopback.


## Approaches and evidence

| Approach | Code | Data, logs and results |
| --- | --- | --- |
| Compare real-only and mixed ACT | [Teacher exports](export_demos.py), [synchronized feature preparation](prepare.py), [relative-action policy](policy.py), [training](train.py), [scoring](evaluate.py) | [Physical clip manifest](../single_apple/evidence/recovered-approaches.json) · [Real-only training record](evidence/real-only-training-5000.json) · [Mixed training record](evidence/mixed-training-5000.json) · [Paired cases and saturation diagnosis](evidence/paired-act-results.json) |
| Recover from learned-policy stalls | [Diagnose stall](diagnose_stall.py), [teacher recoveries](corrective_demos.py), [absolute waypoint training](train_waypoints.py), [M6 trials](m6_trials.py), [waypoint runtime](waypoint_act.py) | [Five held-out M6 outcomes](evidence/m6-corrective-evaluation.json) · [Corrective loop and control comparison](../../CHANGELOG.md#3-december--front-pick-act-control-saturation-and-corrective-demonstrations) |
| Tighten contact scoring and qualify single and sequential picks | [Calibrate cup approach](calibrate_rim.py), [seal audit](audit_seal.py), [strict-rim demonstrations](orchard_demos.py), [fixed M6](stage1.py), [eight mounts](stage2.py), [selection and sequential scenarios](qualify_orchard.py) | [Air-gap negative control](evidence/air-gap-control.json) · [Per-attempt stage outcomes](evidence/qualification-attempts.json) · [Published scenario checkpoints](../../CHANGELOG.md#hugging-face-scenario-releases) |
| Test registration, joint play, and runtime reliability | [Board registration](station_registration.py), [camera and basket variation](basket_variation.py), [device conditions](device_conditions.py), [reliability campaign](reliability.py) | [840-attempt ledger](../../docs/digital-twin/reliability-attempts.csv) · [Final 270-run audit](../../docs/digital-twin/confirmation-audit.json) · [Stage 4 reliability release](https://huggingface.co/plukplay/scenario-4-sequential-harvest-sim-v1/tree/b94d7f1ffd61ff7675473c6b1585177ecf841e0a) |
| Register recorded station poses and preview physical inputs | [StartTrial1 calibration](starttrial1_calibration.py), [M6 pose transfer](starttrial1_m6_poses.py), [LeLab decoder](../../station/lelab/lelab/stage4.py) | [StartTrial1 dataset](https://huggingface.co/datasets/jonathanb582/starttrial1_20261204_091602/tree/a9bbf8dde45f466c0175ab37f563a53bcf37c537) · [Recorded-station release receipts](evidence/starttrial1-releases.json) · [Read-only prediction records](evidence/physical-shadow.json) · [Physical-run log index](../../docs/lelab-runs/README.md) |

The [dashboard implementation](dashboard.py) reads live artifacts under `data/front_pick_act/`. The evidence files checked in here preserve the historical numerical results. Original media paths in those records refer to the recorded workspace or dashboard.

## Reproduce locally

Run from the Northstar workspace on the Mac. The two Python environments are the existing MuJoCo and challenge environments. Set `NORTHSTAR_FRONT_PICK_OUTPUT` to a new directory to keep another experiment separate.

```bash
sim=simulation/.venv/bin/python
ml=station/.venv/bin/python
scripts=experiments/front_pick
seeds=(14 60 5 7 2 33 4 75)

"$sim" "$scripts/export_demos.py" --historical-pump --seeds "${seeds[@]}" --workers 3
"$sim" "$scripts/audit_demos.py" --source data/front_pick_act/demos --seeds "${seeds[@]}"
"$ml" "$scripts/prepare.py" --domain real
"$ml" "$scripts/prepare.py" --domain sim --seeds "${seeds[@]}"

for arm in real_only mixed; do
  "$ml" "$scripts/train.py" --mode "$arm" || exit 1
  for step in 1000 2000 5000; do
    "$ml" "$scripts/evaluate.py" --mode "$arm" --split validation --step "$step" || exit 1
  done
  "$ml" "$scripts/evaluate.py" --mode "$arm" --split test || exit 1
done
"$ml" "$scripts/check_teacher.py" --workers 3
"$ml" "$scripts/report.py"
```

## Data and policy interface

- For each simulated pick, the exporter writes a full-resolution, 30 Hz H.264 recording and a frame-aligned NumPy archive. Row `i` has the filtered RGB image and measured state immediately before step `i`, the absolute joint setpoint and pump actually accepted for that step, the joint-write flag, phase and simulation time. The stored tick time is relative to the complete two-apple harvest. The per-layout manifest records the target pixel, layout, front angles and deposit. Only complete harvests are published.
- The real source is the 16 human-guided training clips from the recovered manifest, extended through the original in-clip transport and final pump-off command. The extractor reads their original videos and aligns the recovered leading frames with the curated state arrays. Camera pixels were annotated at the source mount of the apple visibly removed. Physical serial setpoints are unavailable. For training, each chunk follows the future recorded joint poses at bounded two-degree increments every nine ticks. The physical pump labels are the recorded commands. Padding masks stop the supervised series at edits and marked joint discontinuities. Source validation, test and supplementary clips are excluded from fine-tuning.
- Preprocessing resizes both domains to 256 × 192, applies ImageNet normalization and appends the two normalized target pixel coordinates to the seven measured state channels. Each arm starts from the same real ACT checkpoint and seed. Both retain the frozen ResNet-18, fine-tune the transformer and action head, and use deterministic action-chunk training. The learned output is six joint displacements from the observed pose at the start of the chunk and a pump logit. The policy predicts 36 frames and replans every nine.
- Each checkpoint has a LeRobot ACT configuration and safetensor weights plus `front_pick.json`. Use `FrontPickPolicy.chunk(rgb, state, target_px)` in `policy.py` to preprocess the camera and target, anchor the predictions to measured joints and convert pump logits into physical adapter inputs. Loading the raw weights directly in the stock LeLab dialog omits these steps.
- The mixed sampler uses four real and four simulated windows in each batch of eight. Each domain selects a clip uniformly and draws half of its windows uniformly within that clip and half by phase. Both arms run 5,000 optimizer updates and save three checkpoints.

## Outcome measurement

Four validation layouts select a checkpoint for each arm. Eight further paired layouts compare the selected checkpoints, including four mild starting-pose offsets. Both fruit-type arrangements and seeds are disjoint from training. The first targets in the final suite cover all eight mounts. The twin enforces the physical policy adapter, including joint limits, the two-degree measured-position cap and the 0.30 s write interval.

A successful harvest requires both correct apples settled in the red basket and zero distractor picks. The evaluation stops on a wrong attachment, distractor movement above 3 mm, or a grasp outside the 30° front cone. It measures the cup axis, fruit surface vector and final 15 mm of observed approach travel. A pick has a 190 s budget and stops earlier after 15 s with less than 0.2° range on every joint. Simulator attachment, mount identity and basket occupancy are available for scoring and phase handoff. The policy sees only RGB, the selected pixel, measured joints and pump state. Read `comparison.json` for the paired outcomes and paths to the saved replays.


## Basket-only suction release

The active teacher and waypoint ACT runner command suction on at the first movement. It stays on through approach, front contact, retreat, transport and lowering. When the measured joints reach the final basket pose, the pump switches off for the drop and cup withdrawal. Reaching the withdrawal waypoint rearms suction. The sequence is deterministic for every active checkpoint, including the earlier M6 checkpoint with a learned pump output.

The original mixed model supplies joint commands for the first 30 simulated seconds of a corrective demo. The scripted teacher takes over from that exact state. Each recording contains the filtered webcam at 5 Hz, the joint and pump commands at 30 Hz, contact angles and absolute joint waypoint labels. The waypoint ACT starts from the original mixed transformer, takes the detected mount as input and predicts a chunk of absolute joint poses and holding offsets. The servo uses encoders to reach each waypoint within the adapter limits.

```bash
ml=station/.venv/bin/python
scripts=experiments/front_pick
"$ml" "$scripts/corrective_demos.py" --seeds 14 60 5 7 --handover 30
"$ml" "$scripts/train_waypoints.py" --name basket-release-v1
"$ml" "$scripts/eval_waypoints.py" --name basket-release-v1 --split development
"$ml" "$scripts/eval_waypoints.py" --name basket-release-v1 --split heldout
```

A single-apple trial must switch suction off exactly once with the selected apple over the red basket, rearm after withdrawal and keep the apple settled for a further second. The evaluator checks the three front-angle measures and motion of every other mounted fruit. The dashboard lists the pump transitions and video per attempt. New full-resolution teacher exports use the same release rule by default and write to `demos/basket-release`. Earlier native-pump results remain available under the previous schedule on the dashboard.

## Eight-mount, two-apple harvest

From the standing-camera image the detector selects a red apple and assigns its mount. A small appearance comparison distinguishes the two recorded toy orientations at that mount. One ACT checkpoint predicts both orientation-specific motion and pump outputs from the mount and basket slot. The servo tracks the selected outputs from measured joint angles. Once the simulated vacuum switch confirms attachment the approach ends. After release the arm returns to the observation pose and scans the tree again.

The rim training dataset uses shuffled trees with two apples, three pears and three oranges. Each mount appears in both basket positions and both apple orientations. The held-out suite uses a different shuffled layout for each of the 28 apple-mount pairs and perturbs the initial joint angles by up to four degrees each. Evaluation checks both front contacts, both in-basket releases, continuous occupancy of the first apple during the second pick, a clear final tree scan, and at most 3 mm of pear or orange motion.

Run a new layout in the native viewer from the Northstar workspace:

```bash
station/.venv/bin/mjpython experiments/front_pick/orchard_trials.py --name orchard-rim-v4 --split live --speed 2
```

Generate training labels using the saved teacher calibration, fit a separately named checkpoint and evaluate it:

```bash
ml=station/.venv/bin/python
scripts=experiments/front_pick
"$ml" "$scripts/orchard_demos.py" --workers 4
"$ml" "$scripts/train_waypoints.py" --name orchard-rebuild --verified-contact
"$ml" "$scripts/orchard_trials.py" --name orchard-rebuild --split development
"$ml" "$scripts/orchard_trials.py" --name orchard-rebuild --split heldout
```

### What counts as suction contact

The cup CAD has an open center and a lip spanning 7.2–7.7 mm in radius. Sixteen collision segments follow that lip. The central opening is clear for fruit collisions. The current attachment rule requires positive normal force on at least two rim segments, with loaded points at least 3 mm apart, continuously for 100 ms. The result records force, contact spacing, segment count and signed gap over 50 physics steps before the fruit’s stem is released.

The last 30 mm and 15 mm of cup travel must be within 8° of straight toward the printed panel. The cup-to-fruit-center line must also be within 8°. The wrist can tilt up to 18° at contact. Rim contacts lie around the cup circumference, and each point used for verification must lie within 48° of the apple’s front pole. At M2 a straight approach still requires wrist tilt with the fixed base and current joint limits.

Each live trial saves the standing-camera rollout and two synchronized close-up views of contact. The overlay marks the contact location and minimum simulated normal force over the seal window. These measurements establish contact in MuJoCo. Airtightness and suction pressure require physical measurement.
