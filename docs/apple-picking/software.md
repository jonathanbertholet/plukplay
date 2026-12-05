# Apple Picking software and system boundaries

The primary path is the supplied MechArm270 and LeLab bundle. Run its pinned environment from `IMECHackathon2026`; keep it separate from Northstar's earlier ElRobot environments.

## System architecture

```mermaid
flowchart LR
    Person[Robot Controller] --> UI[LeLab on localhost 8000]
    Camera[OAK-D Lite RGB camera] --> Bridge[Platform camera bridge]
    Bridge --> UI
    UI --> Adapter[MechArm adapter]
    Adapter --> Arm[USB serial MechArm and pump]
    UI --> Dataset[LeRobot demonstrations]
    Dataset --> Training[Training on selected compute]
    Training --> Checkpoint[Policy checkpoint]
    Checkpoint --> Rollout[Supervised LeLab rollout]
    Rollout --> Adapter
    Logger[Team member] --> Notes[Northstar notes console on 8780]
```

LeLab owns the live serial connection and coordinates teleoperation, recording, and inference. The adapter exposes six joint angles and an optional pump channel. The OAK-D bridge supplies color images as a webcam; the bundled baseline does not provide depth-based picking just because the camera has depth hardware.

## Pinned baseline

| Component | Local bundle |
| --- | --- |
| Python | 3.12 |
| LeRobot | v0.6.0 |
| LeLab | Customized source under `IMECHackathon2026/lelab/` |
| Robot adapter | Source under `IMECHackathon2026/mecharm/` |
| Serial SDK | `pymycobot==3.9.7` |
| Camera SDK | `depthai>=2.24,<3` |
| Environment | `pyproject.toml` and `uv.lock`, or `environment.yml` and `requirements.txt` |

Source: [dependency definition](../../IMECHackathon2026/pyproject.toml). The launcher adds the local LeLab and adapter sources to Python's path, including training and inference subprocesses. Normal LeLab use does not require separate installation of those sources. Direct LeRobot CLI discovery has a separate adapter installation step in the [station README](../../IMECHackathon2026/README.md).

## Laptop setup reference

These commands are for the team to run when preparing its chosen laptop. They are documentation, not a record of completed installation. Use the [full station README](../../IMECHackathon2026/README.md) for platform prerequisites and troubleshooting.

### Ubuntu 24.04

From the bundle directory:

```bash
cd /Users/jonathanbertholet/Projects/Northstar/IMECHackathon2026
./scripts/setup_system.sh
uv sync --locked
LELAB_MECHARM_TREE_BOUNDARY=northstar-20261203 ./launch.sh --no-open
```

On another laptop, use the location where the complete bundle was copied. System setup installs camera and video dependencies and configures serial access; if it adds the user to `dialout`, log out and back in. The launcher temporarily disables Intel IPU6 cameras and normally bridges the OAK-D at `/dev/video9`, camera index **9**, **640×480 at 30 fps**. The robot's usual serial port is `/dev/ttyACM0`; use the actual detected port.

### This Mac

The local README adds a macOS path. Create the environment on this Mac; do not copy a Linux `.venv`.

```bash
cd /Users/jonathanbertholet/Projects/Northstar/IMECHackathon2026
GIT_LFS_SKIP_SMUDGE=1 uv sync --locked --no-dev
LELAB_MECHARM_TREE_BOUNDARY=northstar-20261203 ./launch.sh --no-open
```

Prerequisites listed by that README are uv, ffmpeg, and Git LFS. Run the OAK-D UVC bridge in a second terminal from the same directory:

```bash
.venv/bin/python -u scripts/oakd_uvc_bridge.py --resolution 480p --wait
```

Keep the bridge running. After it reports `OAKD_UVC_READY`, select **OAKD-Virtual** in LeLab. For this Mac, use the saved 640×480 native 60 Hz mode and record the dataset at 30 fps. macOS assigns the index; do not assume index 9. Use the actual `/dev/cu.*` serial device. Handle any macOS camera or USB accessory permission prompts yourself. The local README states that robot motion, recording, and training have not been tested on this Mac.

### PlukPlay on this Mac

Each link opens the run settings for a locally installed checkpoint. Opening the form leaves the arm idle. [Stage 1](http://localhost:8000/plukplay/1) · [Stage 2](http://localhost:8000/plukplay/2) · [Stage 3](http://localhost:8000/plukplay/3) · [Stage 4](http://localhost:8000/plukplay/4)

Each release is already staged under `data/front_pick_act/policies/` with its config, weights, and waypoint metadata. LeLab loads those files on CPU from the workspace. Keep the existing `.venv`, which includes LeRobot, the serial and camera SDKs, and MuJoCo for the imported Northstar waypoint runtime. Loading the local releases works offline and needs no Hugging Face login.

If LeLab is already running, finish any active work and stop its launcher with **Ctrl+C**. Start the updated server from the bundle directory and leave that terminal open. Use the tree boundary profile below for the recorded Northstar geometry only. [Tree boundary and geometry](#tree-boundary)

```bash
cd /Users/jonathanbertholet/Projects/Northstar/IMECHackathon2026
LELAB_MECHARM_TREE_BOUNDARY=northstar-20261203 ./launch.sh --no-open
```

From a second terminal in the same directory, load all four models through the running localhost service. You can append a scenario number to load just that release. Each result reports whether its model loaded into the decoder.

```bash
.venv/bin/python scripts/plukplay.py load
```

The CLI prints a timestamped command-log path before contacting LeLab. A failed model load, an unreachable localhost service or a rejected start appears there. An accepted powered run also prints its worker log, which records checkpoint load, USB and camera setup, the measured frame rate, commanded and measured joints by phase, and any exception. On this Mac both logs are in `~/.cache/huggingface/lerobot/inference_logs/` unless `HF_LEROBOT_HOME` overrides the cache root.

This station uses `standing_cam` bound to `OAKD-Virtual` at 640×480. The working December 3 training recordings used AVFoundation’s native 60 Hz capture mode and saved H.264 video at 30 fps. The IMX214 bridge delivers approximately 30 distinct RGB images per second. Its saved camera profile uses `fps: 60` for the host mode and `source_fps: 30` for PlukPlay’s delivery check. A 60 fps RGB source can use `fps: 60` without an override. [Local LeLab](http://localhost:8000) · [IMX214 frame-rate limits](https://docs.luxonis.com/hardware/sensors/IMX214)

On this station, start the bridge in a separate terminal with `.venv/bin/python -u scripts/oakd_uvc_bridge.py --resolution 480p --fps 30 --wait` before starting LeLab. Connect the powered MechArm by USB, select **Transponder → USB UART** on the arm, then use **Robot → Calibration → Find** in LeLab to select its current `/dev/cu.*` serial port.

#### First powered movement on the stock arm

In the localhost dashboard, click the play button beside the imported PlukPlay checkpoint. Place one apple at M6 for Scenario 1. For the first movement, choose **Single ACT step** and confirm the calibration and workspace. If the camera and tree are in their recorded positions, choose **Confirm recorded positions and start one ACT step**. If the camera moved, supply the current mount pixels and choose **Start one ACT step**. Keep the inference page open while it runs. The dashboard displays the saved RGB source rate for `standing_cam` and shows the outcome and worker log path. **Start taught approach** and **Start full harvest** use the station inputs described below.

The saved robot is `Robot` at `/dev/cu.usbserial-58690042141`. If that port is still correct, keep the saved binding. Place one apple at M6. Begin with the cup empty and clear of the tree and basket, with room for a small joint step. End any recording, teleoperation or calibration session. Once the bridge and updated LeLab are running, use this command from the bundle directory if the camera and tree are still in the recorded positions.

```bash
.venv/bin/python scripts/plukplay.py step 1 --same-camera-setup --interlock-confirmed
```

`step` loads the selected ACT, finds the target in the camera image and sends one joint command toward its first predicted waypoint. It keeps suction off, bounds each joint to 2°, checks the tree boundary and reports success only after an encoder moves at least 0.4° in the commanded direction on the largest commanded axis. The arm then stops. Each powered command first measures 120 frame intervals and requires at least 29.7 changing RGB frames/s for a 30 fps source or 59.4 for a 60 fps source. The terminal prints the run log path. Ctrl+C stops the worker. Losing the CLI heartbeat for three seconds stops further dispatch.

Use the scenario numbers below with their corresponding scenes. If the camera moved, supply `--mount-pixels mount-pixels.json` in place of `--same-camera-setup`. If the **tree moved relative to the arm**, update the physical boundary registration before powered motion.

#### Camera registration and preview

Register the camera in its current position before placing fruit. Run `.venv/bin/python scripts/plukplay.py frame standing.jpg` to save a camera frame, then enter the center of each mount in native image pixels in `mount-pixels.json`. The JSON object has keys `M1` through `M8`, each with an `[x, y]` pair measured from the top left. Start a MechArm recording with `standing_cam` in LeLab to supply fresh encoder and camera data. With the recording capturing, run the preview for the scene you set up.

| Scenario | Scene |
| --- | --- |
| 1 | One apple at M6 |
| 2 | One apple on any mount |
| 3 | One apple among pears and oranges |
| 4 | Two apples among pears and oranges |

```bash
.venv/bin/python scripts/plukplay.py preview 1 mount-pixels.json
.venv/bin/python scripts/plukplay.py preview 4 mount-pixels.json
```

Each preview reports the detected mounts, the nine initial joint-and-pump samples from the measured pose, and the 19 nominal phase targets before physical retargeting. The preview sends zero policy writes. For Scenario 4, once the scene has one remaining apple, use `preview 4 mount-pixels.json --pick 2` to decode the second-pick slot from its fresh observation. The camera capture rate and the decoder’s 30 Hz interpolation cadence are separate settings.

#### Approach and full harvest

For a supervised Stage 1 pick on the recorded layout, open the starttrial1 launcher and keep **Use training recordings** selected. Episode 7 supplies the arm poses for transfer and red-basket release. The apple in that recording was at M3. Two earlier demonstrations with apples at both M3 and M6 supply the mount displacement used to estimate M6 contact. The standoff is 30 mm in front of this estimate. Keep the tree orientation and red-basket placement consistent with the recordings. ACT commands the pump and pauses for lift and release approval. The physical attempt is logged as unscored. [Supervised M6 launcher](http://localhost:8000/plukplay/1?profile=starttrial1&mode=supervised) · [Coordinates and source frames](../../IMECHackathon2026/configs/starttrial1-m6.json)

For a custom approach, use LeLab teleoperation to position the cup at the clear standoff for the chosen mount. With the arm stationary and teleoperation active, save that measured pose. Return the arm to its clear observation position, end teleoperation, then run the approach.

```bash
.venv/bin/python scripts/plukplay.py teach M6.approach poses.json
.venv/bin/python scripts/plukplay.py approach 1 mount-pixels.json poses.json --interlock-confirmed
```

For a full harvest, teach the loaded-fruit contact for the selected orientation (`M6.apple_1.contact` or `M6.apple_2.contact`) and the release pose `drop.1` above the red basket. Use the same `teach` command with each label at its measured pose. Register both fruit locations and `drop.2` for Scenario 4. Capture fresh poses if the fruit or basket moves. The worker anchors the learned approach, contact, release and final observation waypoints to these measurements. Optional `--j1-deadband-deg` applies a measured base-joint compensation in the range 0–1.5°.

Once an independent instrument source is publishing the live file, run the chosen scenario. Use the actual file path on the station.

```bash
.venv/bin/python scripts/plukplay.py run 1 mount-pixels.json poses.json --feedback /path/to/live-state.json --interlock-confirmed
```

The worker sends the decoded six joints and pump through LeLab, waits for a verified seal at contact and checks release above the red basket. Scenario 4 rescans after the first confirmed deposit. The stock station record supplies RGB, encoders and commanded pump state. A calibrated contact/vacuum source and tracked basket observations still have to be supplied for automatic harvest. [Physical transfer measurements](act-handoff.md#transfer-to-the-physical-station)

An interrupted harvest stops the arm and preserves its last pump command. Check whether the cup is holding fruit before opening the exhaust. The instrument producer must atomically replace a JSON file on the same host clock as Python’s `time.monotonic()`. Each snapshot supplies the following measurements.

| Field | Measured value |
| --- | --- |
| `sampled_at`, `vacuum_sealed` | Acquisition time within 100 ms and an independent boolean switch reading |
| `seal_time_s`, `sample_period_s`, `rim_trace` | On a sealed reading, retain the first positive edge for this pick and at least 100 ms of pre-edge samples at intervals of 20 ms or less. Each row has `time_s`, `pump_on`, `force_n`, `segments`, `span_mm` and `gap_mm`. |
| `over_red` | Map of selected mount ID to whether its attached fruit is over the registered red basket |
| `basket_period_s`, `basket` | Tracker period of 100 ms or less and a per-fruit map keyed by original mount. Each entry has booleans `inside_red`, `settled`, `detached` and a measured `withdrawal_mm`. |
| `basket_history` | Chronological rows with `sampled_at` and `basket`. Retain at least two seconds so the worker can verify continuity across the USB exhaust pulse. Keep tracking the first fruit during pick two. |

The worker checks for withdrawal of at least 20 mm and one second of settled containment. The sensor definitions and thresholds are in the [feedback implementation](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/pick_feedback.py).

### Windows

Follow the attendee guide's **M5 New Basic Driver / SER Windows** instructions and note the detected COM port. Create the bundle environment with uv or Conda, then use `launch.py`. The OAK-D UVC bridge runs separately. The README documents CPU-only PyTorch as the default Windows lock behavior and gives a separate CUDA installation route. Hardware workflows on Windows remain unverified in the source README.

## Configure LeLab manually

Open [the local LeLab interface](http://localhost:8000) yourself. Create a saved robot, open its gear icon, choose **MechArm270 M5**, and set its actual serial port. Verify factory calibration; setting all six servo zero points is a permanent operation reserved for the exact manufacturer pose and mentor guidance.

Add the camera with a stable name such as `standing_cam` and use the resolution and frame rate for the chosen workflow. PlukPlay uses 640×480 and checks the configured 30 or 60 fps source rate. The camera name, geometry, and viewpoint must remain consistent between demonstrations and rollout. Enable the pump for the apple-picking task. Save the actual values in the [station record](templates/station.md).

## Tree boundary

The launch commands above enable the boundary for the recorded Northstar layout. Use the profile with the same arm calibration, suction tool, and tree pose relative to the arm base. If that geometry changes, re-register the tree before using the profile again.

The 24 bare-magnet holds give a plane 163.1 mm from the arm-base origin. The fit uses the recorded joints, the MechArm270 M5 forward kinematics and the 93.24 mm flange-to-cup distance from the robot and tool model. The guard keeps the modeled moving links and tool at least 0.5 mm in front of that plane and caps the firmware speed setting at 3. The configured clearance is smaller than the measured fit residuals of 0.9 mm RMS and 2.2 mm maximum. The real station's tracking and stopping distances still need measurement. [Recorded holds](../../data/clean_set_magnet_map_152304/magnet_contact_poses.csv) · [Boundary implementation](../../IMECHackathon2026/mecharm/lerobot_robot_mecharm/tree_boundary.py)

LeLab checks the joint range between the measured pose, previous target and proposed target before sending a move. This covers joint, Cartesian and rotation controls, powered recording and policy rollouts. A policy step blocked by the boundary stops the rollout. For a rollout, clear **Move to the home pose (all joints 0°) before starting** and start from a clear pose. The all-zero pose puts the cup beyond the tree plane. The boundary applies to powered motion. Hand guiding, contact force through the fruit and the station's physical interlock remain separate.

## Existing Northstar tools

| Tool | Role in this challenge |
| --- | --- |
| LeLab at port 8000 | Primary interface for the physical MechArm, demonstrations, training, and rollout |
| `northstar-lelab` MCP | Optional authenticated access to saved robot state, snapshots, bounded control, recording, and local training; see [MCP guide](../../IMECHackathon2026/docs/MCP.md) |
| Northstar console at port 8780 | Optional manual phase and outcome log |
| MuJoCo and pilot | Earlier ElRobot practice environment; its geometry and gripper do not represent this station |
| NormaCore Station and Jetson setup | Earlier ElRobot deployment preparation; not a challenge requirement established by the supplied materials |

The optional notes console starts from the Northstar root:

```bash
./"Start Foundation.command" --event-notes
```

Open [the notes console](http://127.0.0.1:8780) yourself. It stores attempts under `data/foundation/apple/<attempt-id>/timeline.jsonl`. It does **not** automatically read MechArm cameras, joints, or pump state from LeLab. Enter observations in notes; automatic image capture needs a separately configured feedback source.

### Optional feedback bridge

The existing [feedback adapter](../../deploy/apple_feedback.py) serves a `state.json` and optional `frame.jpg` from a dedicated directory. Its use with a Jetson is optional integration work: the source application must publish the files with atomic renames, timestamps, and genuine sensor values. The Mac's `--jetson USER@JETSON_HOST` mode forwards this service over SSH. No supplied material establishes a LeLab-to-bridge connection or an event board for this station.

`config/event.example.json` and `runs/TEMPLATE.json` contain earlier generic or ElRobot assumptions, including an eight-DoF follower field. Use the knowledge base's [station](templates/station.md) and [attempt](templates/attempt.md) templates for the MechArm project.

## Data locations and handoff

The station README places datasets under `$HF_LEROBOT_HOME/<repo_id>` and training outputs under `$HF_LEROBOT_HOME/outputs/train/<job>/`; the default home is `~/.cache/huggingface/lerobot`. Saved robot configuration also lives under the user's LeRobot cache. Record actual absolute paths for the chosen machine.

Keep documentation and configuration descriptions in Git. Keep camera recordings, datasets, model weights, credentials, and `.cache/lelab-mcp.token` out of Git. Before moving a job to another machine, hand over the dataset identity, adapter and LeRobot versions, camera mapping, action order, training configuration, and intended checkpoint path. Uploading data or using external compute is a separate team decision.
