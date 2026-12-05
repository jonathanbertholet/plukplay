# MechArm270 and apple-picking environment

The scene reconstructs the tabletop in six phone photos using the course's MechArm270 M5 URDF, the robot CAD and the dataset's standing-camera footage. The blue stand holds a flat printed tree with eight detachable toys. Two apples, three pears and three oranges face three slotted crates arranged black, blue and red. The suction tool, pump enclosure, hose, wiring and gridded mat are included.

The default scene opens with empty crates and the estimated arm pose in IMG_7622. The photo preset places a loose apple in the red crate. Training can start with one or two loose toys in any of the crates.

The eight fruit centers have an in-sample reprojection RMS of 5.8–13.2 pixels across four 1400×1050 phone views. Those values describe image alignment. The joint angles were estimated from the photo, with wrist roll set to zero. Absolute 3D error, actuator response, fruit retention and suction forces remain unmeasured. [Photo fit and landmarks](reference/photo_fit.json)

## Webcam references

| Decoded 640×480 frame | Visible detail |
|---|---|
| Episode 1 at 50.00 s | The user's linked frame. Fruit is already in all three crates. The tool obscures part of the tree. |
| Episode 2 at 42.03 s | Clear view of the bare printed face. Used to reconstruct its artwork and outline. |
| Episode 4 at 0.00 s | Mounted fruit and the station's framing at the start of a demonstration. |

The frame records include the corresponding six joint readings, pump state and source video. The tool marker texture comes from episode 1 at 36 s. It is visible in Gym training and LeRobot playback. The phone-photo scene opens with the plain tool casing shown in those images. The virtual scene uses a plain background. The dataset includes people holding the apparatus and a background that varies between recordings. [Frame records](reference/webcam/frames.json)

A separate fit compared marked nozzle-tip pixels with the logged joints at 18 times in episode 1. Six samples fell within the 10-pixel fit threshold. The 50 s frame resembles the 46 s pose and gives little independent evidence. Larger residuals elsewhere leave tool-to-webcam placement uncertain. The viewer keeps the phone-derived robot placement. [Webcam fit](reference/webcam/registration.json)

## Robot specifications

| Parameter | Manufacturer specification |
|---|---|
| Robot | Elephant Robotics mechArm 270 M5 |
| Degrees of freedom | 6 rotational joints |
| Nominal reach | 270 mm |
| Nominal payload | 250 g, including the tool load |
| Arm weight | 1 kg |
| Advertised repeatability | ±0.5 mm; repeatability is not absolute accuracy |
| Advertised maximum joint speed | 120°/s; this is not the measured response at the station's speed setting |
| Supply | 8–12 V, 5 A |
| Controller / connection | M5Stack Basic / USB Type-C |
| Station tool and camera | Suction pump; OAK-D Lite |

Source: [manufacturer parameter table](https://docs.elephantrobotics.com/docs/gitbook-en/2-serialproduct/2.6-mecharm_270/2.6.2.1%20%20Introduction%20of%20product%20parameters.html).
The [OAK-D Lite documentation](https://docs.luxonis.com/hardware/products/OAK-D%20Lite)
lists a nominal 54° RGB vertical field of view. Actual cropping, calibration,
focus, placement and exposure still need to match the recorded camera; the
default simulator FOV alone cannot establish that match.

## Dataset contract and a limit mismatch

The [linked dataset](https://huggingface.co/datasets/jonathanb582/set_clean_20261203_131039)
was inspected at revision `84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5`.
The small metadata snapshots are in `reference/`; data/video files remain
outside Git.

| Field | Recorded value |
|---|---|
| `robot_type` / dataset format | `mecharm270` / LeRobot v3 |
| Episodes / frames | 20 / 20,572 (about 11 min 26 s at 30 Hz) |
| State and action order | `joint1.pos` … `joint6.pos`, `pump` |
| Units | Absolute joint degrees, then pump command 0/1; confirmed by the station adapter |
| Camera | `observation.images.standing_cam`, RGB HWC, 480×640×3 |
| Policy / observation cadence | 30 Hz |
| Physical adapter command interval | 0.3 s (distinct from the 30 Hz observation rate) |

The source URDF, manufacturer limits and local adapter disagree. The dataset
also contains values outside the adapter's bounds:

| Joint | Local adapter limits (degrees) | Dataset observed minimum / maximum |
|---|---|---|
| J1 | −160 … 160 | −113.29 / −49.83 |
| J2 | −74.99 … 90 | −52.91 / **100.01** |
| J3 | −174.99 … 45 | −128.75 / **59.23** |
| J4 | −154.99 … 154.99 | −114.78 / **158.90** |
| J5 | −100 … 100 | −97.47 / **100.54** |
| J6 | −179.9 … 179.9 | **−179.91 / 179.91** |

J6 differences are small; J2/J3 differences are material. These are aggregate
metadata bounds, not a row-by-row audit. The recording may include hand-guided
poses; that explanation has not been established. Resolve the physical limits
and calibration before interpreting clipped policy results. The twin defaults
to the existing adapter limits. Replay preserves measured angles without
changing those limits or advancing physics.

## Open the complete scene

On a prepared Mac, open [Start MechArm Twin.command](../../tools/launchers/Start%20MechArm%20Twin.command). It uses `simulation/.venv` and starts paused. From the repository root, `uv sync --project simulation --locked` installs the viewer environment.
First launch converts the COLLADA meshes to OBJ parts, then builds the scene.

| Control | Action |
|---|---|
| Native Control sliders | Six joint setpoints, in radians |
| P / Space | Run or pause physics |
| S | Toggle simulated pump |
| A | Scan the standing camera for visible red apples and save a labeled image and JSON |
| R | Reset the episode to the same seed |
| V | Switch between the standing camera and free camera |
| F | Cycle the six phone camera angles, starting with IMG_7622 |
| Mouse drag / wheel | Orbit / zoom the free camera |
| Close window | Stop |

Paused sliders pose the arm directly. With physics running, they drive its
position servos directly. The manual viewer bypasses the policy adapter's
command pacing; `MechArmTwin.step()` and LeRobot rollout use that pacing.
Use `--basket-contents photo` for the apple in the red crate. With `--randomize`, the seed controls both layout variation and sampled crate contents. Photo cameras all show the selected scene and arm pose.

```bash
simulation/.venv/bin/mjpython simulation/mecharm/view.py --randomize --seed 12
```

To author the XML and converted meshes without launching or exercising physics:

```bash
simulation/.venv/bin/python simulation/mecharm/build.py
```

Generated assets and their source fingerprints live in ignored
`data/mecharm_twin/`. The earlier ElRobot simulator and its MCP tools keep their
existing scene. Those MCP tools do not control this MechArm environment.

## Run the automatic apple harvest

Open [Run Apple Harvest.command](../../tools/launchers/Run%20Apple%20Harvest.command) to shuffle two apples, three pears
and three oranges across the eight tree mounts and watch the harvest in MuJoCo.
The arm scans at its observation pose, selects one visible apple, approaches
its front face and applies suction. It withdraws the fruit clear of its
neighbors, places it in the red basket, and returns to the observation pose
for a fresh scan. The window stays open on the final scene.

The demo uses scripted inverse kinematics and the twin's physical-policy adapter.
The adapter clips each joint command to 2° from its measured angle, spaces writes
by at least 0.30 s, skips changes below 0.2°, and stops for tracking errors above
15°. The controller waits for the joints at each waypoint. The adapter run has
a 600 s simulation budget and its saved video plays the motion at 6× speed.
The twin models the joints and suction dynamics approximately.
The camera selects the target. A table supplies the nominal 3D position for each
numbered mount. Simulated attachment state supplies grasp feedback, and basket
contacts, fruit bounds and velocity determine whether a released apple has settled.
Before placing the second apple, the controller reads where the first settled and
selects the other end of the basket.
At attachment the controller measures the cup axis, the direction from the cup
to the apple center, and the final approach travel relative to the inward tree
normal. All three must be within 30 degrees. Every pear and orange must remain
attached to its mount and within 3 mm of its starting position throughout the run.

For comparison, forward kinematics of the first pump-on joint sample in each
of the 24 curated physical clips gives a median cup-axis angle of about 37°
to the reconstructed panel normal (range 14–63°). These estimates depend on
the twin's base, tool and panel registration. The recordings contain the pump
command; the moment the cup sealed was not measured.

From the workspace root, run `"./tools/launchers/Run Apple Harvest.command" --seed 41` for a
reproducible shuffle. Use `--reference` for the original layout or `--swap` for
the original single apple–pear swap. To run without a window, use
`simulation/.venv/bin/python simulation/mecharm/harvest.py`. Each attempt writes
the camera scans, a two-view video, accepted joint writes and the measured result under
`data/mecharm_twin/harvests/` in a new timestamped folder.
Use `--start-joints 0 0 0 0 0 0` to simulate a zero-pose start. The arm moves
from the selected starting configuration to the observation pose before the
first scan. Clearance along that move depends on the starting configuration.
Use `--control direct` to reproduce the earlier fast-servo demo.

Run `simulation/.venv/bin/python simulation/mecharm/harvest_batch.py --episodes 28 --seed 41 --control adapter`
for a balanced batch. Each group of 28 covers every possible pair of apple mounts
once and randomizes the other six fruits. The runner samples distinct fruit-type
layouts and saves the planned seeds, RGB scans, measured contacts, deposits,
failures and a summary under `data/mecharm_twin/batches/`. Pass an earlier
`summary.json` with `--exclude` to reserve fresh layouts for evaluation.
Omitting `--control` in the batch runner selects the historical direct-servo benchmark.

The [front-pick ACT experiment](../../experiments/front_pick/README.md) records
the camera, measured pose and adapter-accepted action for each step of a pick.
It includes commands for training the real-only and mixed policies and comparing
their checkpoints in closed loop on held-out fruit layouts.

## Detect apples in the picking workflow

Open the twin and press **A** from any viewer angle. The scan uses the current
640×480 RGB standing-camera frame. The viewer shows the scan time, mount IDs,
and centers in pixels from the top left. The matching labeled PNG and JSON
share a timestamp under `data/mecharm_twin/scans/`.

The picking program can use the same function at the observation pose and
again after each deposit:

```python
from mecharm_twin.apple_detection import REFERENCE_MOUNTS, detect_apples

rgb = twin.observation()["observation.images.standing_cam"]
apples = detect_apples(rgb, mount_centers=REFERENCE_MOUNTS)
target = next((a for a in apples if a["mount_id"] in taught_paths), None)
```

Here `taught_paths` is the controller's mapping from mount ID to pick path.
Detections are ordered from top to bottom. The controller can execute one
supported path, confirm the deposit, then acquire a fresh frame. An empty
list means no red apple was visible in the crop. Occlusion can hide fruit.

The detector thresholds red inside the tree-canopy crop. Each result includes
an inclusive `bbox_xyxy`, a `center_px`, and a `mount_id`. The reference map
uses the default twin camera and tree placement. An unmatched or ambiguous
center has a null mount ID. The viewer omits mount assignments on randomized
or custom stations. For a changed view, pass its measured `mount_centers`
and `canopy=(left, top, right, bottom)` to the function.

From the workspace root, a batch job can also scan a saved frame and read
the JSON from standard output:

```sh
simulation/.venv/bin/python simulation/mecharm/mecharm_twin/apple_detection.py \
  data/mecharm_twin/standing_cam.png --reference-layout --annotated /tmp/apple-scan.png
```

## Configure the station

Copy `mecharm_twin/station.json` to `config/mecharm-twin.local.json` at the
workspace root, then supply `--station config/mecharm-twin.local.json`. The
config file must contain the full configuration. It is not a partial overlay.
Set `randomization.enabled` to `false` while matching a specific station.

Coordinates are metres in the mat frame. +X points along the crate row toward red, +Y points toward the tree and +Z points upward. Angles in the configuration are degrees. The reported joint angle plus `joint_zero_offsets_deg` gives the model angle. The base, pump enclosure, tree and crates each have their own placement in this frame.

For camera calibration, enter `intrinsics_fx_fy_cx_cy` for the actual 640×480
stream and set camera `position_m` / `look_at_m`. The default station uses
`camera.image_profile = "recorded_webcam"` for policy observations, apple scans,
saved policy video and the standing-camera view (**V**). The profile applies a
color correction fitted to the recorded station and reproduces its 4:2:0 color
resolution. Set `image_profile` to `"raw"` for the original MuJoCo RGB.
Existing custom station files that omit this field use raw RGB.
[Calibration measurements](reference/webcam/calibration.md)

Projection uses a pinhole camera. Lens distortion, rolling shutter, motion
blur, time-varying focus and codec block artifacts remain unmodeled.
The suction-tip site and approach axis
are initially estimated from the nozzle mesh (+Y, 79.24 mm from the pump-head
frame origin). They remain configurable because their physical transform is
unmeasured.

The simplified vacuum model requires a close surface, aligned approach and a
seal dwell time. It then replaces the stem weld with a cup weld at the current
contact frame, rather than teleporting the fruit. The weld releases with pump
off or excessive constraint force. This is a task proxy: it does not simulate
vacuum pressure, cup deformation, leakage, a measured stem breakaway force or
the material of the challenge's artificial fruit.

The robot meshes use convex hull contacts per CAD part. Robot-to-robot self
collisions are disabled; environment contacts remain enabled. This means the
scene cannot certify self-collision avoidance. Per-link masses, inertia and
servo gains are placeholders, even though the advertised total arm mass is
known. Mesh textures and optical CAD materials are approximated by diffuse
colours.

## Train using virtual episodes

Install the optional Gymnasium interface into the Python environment used by
your trainer (the prepared station environment is one option):

```bash
uv pip install --python station/.venv/bin/python -e './simulation/mecharm[training,replay]'
```

This also installs the simulation-only LeRobot plugin. It uses the station's
existing LeRobot installation; it does not install or replace LeRobot.

```python
from mecharm_twin.training import HarvestEnv

env = HarvestEnv(seed=42)
observation, info = env.reset(seed=42)
# Feed observation into your trainer/policy; its action is an absolute target:
# [J1_deg, J2_deg, J3_deg, J4_deg, J5_deg, J6_deg, pump_0_to_1].
# observation, reward, terminated, truncated, info = env.step(action)
env.close()
```

The Gymnasium observation is a dict containing the seven-element float32
`observation.state` and uint8 480×640×3
`observation.images.standing_cam`. Privileged fruit positions are in `info`
for diagnostics or an explicit expert, rather than in the policy observation.
Reset seeds reproduce the randomization. Headless rendering needs an OpenGL
context; on Linux configure MuJoCo's EGL backend for the training machine.

By default, Gym resets vary fruit centers, masses, colors, friction, crate positions, lighting, camera position and motor gains. The photographed fruit sizes stay fixed. Each crate has an independent 25% chance of receiving one or two loose fruit. This is a training setting chosen for variety. Preloaded toys can collide, move and be picked up. They are excluded from harvest rewards and success counts. A stable deposit may rest on another fruit supported by the target crate. The `info["preloaded"]` list contains the loose toys that started in the episode.

```python
observation, info = env.reset(seed=42, options={"randomize": False, "basket_contents": "empty"})
observation, info = env.reset(seed=42, options={"randomize": False, "basket_contents": "photo"})
observation, info = env.reset(seed=42, options={"basket_contents": "sample"})
```

The proxy reward gives +2 for first picking an apple, +10 for depositing an
apple in the target basket and letting it settle for 0.3 s, −10 for picking
or depositing a distractor, −0.01 per control tick and small penalties for
robot/environment contacts. Deposit bonuses are paid once per fruit. Success
requires all initially mounted apples currently settled in the target basket and no distractor
picked. Picking a pear or orange ends the episode as a failure. The default
time limit is 60 s. Rewards and completion are synthetic task definitions,
not a validated measurement of real picking quality.
Exceeding the adapter tracking limit ends a training episode with a −10
penalty; LeRobot playback instead raises an error, as the physical adapter does.

`control.mode="adapter"` reproduces the local policy adapter's target
clipping, 2° steps from measured pose, 0.3 s command interval, deadband,
tracking limit and pump hysteresis. `"direct"` accepts bounded absolute
targets every tick for a training curriculum; switch back to `"adapter"`
before comparing with real deployment. Neither mode identifies actual servo
response or serial latency.

A simulator supports reinforcement learning immediately through this API.
LeRobot imitation learning also needs virtual expert demonstrations or
teleoperated trajectories; creating a scene alone does not generate an expert
dataset. No model is trained by the launcher or by this change.

## Try a trained LeRobot checkpoint later

For a visible ACT attempt with a saved policy-camera video and task results:

```bash
station/.venv/bin/mjpython simulation/mecharm/rollout.py \
  --policy /absolute/path/to/pretrained_model \
  --output data/act_sim_run --duration 60 --hold-open
```

This uses the checkpoint's own LeRobot pre/post-processors and runs only the
virtual robot. P pauses, V switches to the policy camera, and Q stops. The
duration is simulated time, with a default 180-second wall-time limit. The final
scene stays paused with `--hold-open`. The output directory contains
`standing_cam.mp4`, first/last camera images, `trajectory.jsonl`, and
`result.json` with the simulator's picked/collected counts. These counts use
the approximate suction and harvesting rules described above.

Use the station's existing LeRobot 0.6.0 rollout and checkpoint processors, with
the new robot type **`mecharm270_twin`**:

```bash
station/.venv/bin/lerobot-rollout \
  --strategy.type=base \
  --policy.path=/absolute/path/to/pretrained_model \
  --robot.type=mecharm270_twin \
  --robot.id=sim \
  --robot.seed=42 \
  --task='apple. pick 1' \
  --fps=30 --duration=60
```

The recorded task text is `apple. pick 1`. LeRobot rollout starts in the reference scene. Set `--robot.randomize=true` to sample episodes, or select `--robot.basket_contents=photo` for the red-crate apple.
The adapter exposes `pump.pos` to LeRobot's `*.pos` rollout filter while keeping
it seventh in the state/action vectors, following the physical station
adapter. Policy preprocessing and action denormalization remain the checkpoint's
own LeRobot processors. The simulated robot has no serial-port or real-camera
settings. Headless rollout still renders synthetic camera observations.
On macOS, showing a native viewer additionally requires running the rollout
entry point with `mjpython` and `--robot.show_viewer=true`.

LeRobot rollout advances one simulated 1/30 s control interval per action;
slow inference therefore runs slower than wall time. It does not reproduce
the effects of real inference latency. This plugin exposes the scene for
policy playback; use the Gymnasium interface for harvesting rewards and
episode termination.

## Replay a local dataset episode

With the optional replay dependency installed, use that environment's `mjpython`:

```bash
station/.venv/bin/mjpython simulation/mecharm/view.py \
  --dataset-root /absolute/path/to/set_clean_20261203_131039 --episode 0
```

Replay reads only local state/timestamp columns from LeRobot v3 Parquet and
never connects to hardware. Press P to play. Recorded angles outside adapter
limits are displayed exactly and reported at startup. Replay is kinematic;
it is not a physics rollout. The recorded dataset does not provide measured
fruit poses, so this mode does not reconstruct fruit or basket trajectories
from video. Tree and fruit start at the configured reference positions.

## What remains to match the real station

Measure the base/table/tree/basket transforms and fruit positions/dimensions;
confirm actual joint ranges and encoder zeros; calibrate the camera at the
recorded resolution and the flange-to-cup transform; identify motion response,
lag, sag and joint friction; measure fruit masses, attachment breakaway forces,
cup sealing delay and holding/release behaviour. Use matched recorded poses
and images to quantify position, image-alignment and timing errors. Set accuracy
targets appropriate to picking, then assess sim-to-real transfer against them.
No percentage of real-world fidelity has been measured.

At your request on 3 December 2026, `rollout.py` ran
`plukplay/act_set_clean_20261203` at revision
`d53e52115a0d40a6d3f9faa6f29046b9b9d9af19` for 1,800 control steps:
60 simulated seconds in about 106 wall seconds on MPS. The arm moved and the
pump activated, with zero fruit picked or collected. The run used the default
seed-0 scene, adapter control limits and the checkpoint's saved processors.
Local evidence is under `data/act_sim_run_20261203/`. This first playback does
not establish real-world fidelity or picking ability. Dataset replay,
Gymnasium training and the separate `lerobot-rollout` plugin path remain
unverified; no automated test suite was run.
