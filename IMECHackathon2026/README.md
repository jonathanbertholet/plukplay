# MechArm270 M5 + LeLab station

A self-contained setup for teleoperating an **Elephant Robotics MechArm270 M5**
(with a suction pump), recording LeRobot datasets, training policies and running
them back on the robot, using a customised [LeLab](https://github.com/huggingface/leLab)
web interface on top of [LeRobot](https://github.com/huggingface/lerobot) v0.6.0.
An **OAK-D Lite** camera is exposed as a normal webcam.

In this Northstar checkout, start with the [Apple Picking project knowledge
base](../docs/apple-picking/README.md) for the challenge requirements, equipment,
team workflow, learning plan, and working templates. This README remains the
detailed station software guide.

![Teleoperation page: live 3D model, end-effector and joint controls, sensors](docs/screenshots/teleoperation.png)

Everything lives in this folder and is referenced by relative paths: copy or
clone it anywhere, create a Python environment with **uv** or **Conda**, and run
`./launch.sh`. LeLab and the MechArm adapter run from source. You don't install
them as packages.

> **Experimental software on real hardware.** Most behaviour is covered by
> automated tests with simulated devices. Only part of it (keyboard joint and
> Cartesian steps) has been exercised on the physical arm. The software stop is
> **not** an emergency stop. Read [Safety](#safety) before connecting the robot.

## Contents

For agent access to the local station, see [LeLab MCP support](docs/MCP.md).

1. [What is in this folder](#what-is-in-this-folder)
2. [Safety](#safety)
3. [Requirements](#requirements)
4. [Installation](#installation)
5. [Launching LeLab](#launching-lelab)
6. [Setting up the robot in LeLab](#setting-up-the-robot-in-lelab)
7. [Teleoperation](#teleoperation)
8. [Recording a dataset](#recording-a-dataset)
9. [Training a policy](#training-a-policy)
10. [Running a policy on the robot](#running-a-policy-on-the-robot)
11. [Working directly with LeRobot (CLI, new models)](#working-directly-with-lerobot)
12. [macOS](#macos)
13. [Windows](#windows)
14. [Configuration reference](#configuration-reference)
15. [Troubleshooting](#troubleshooting)
16. [Architecture and status](#architecture-and-status)

## What is in this folder

```
.
├── launch.sh / launch.py     # start LeLab (camera setup, OAK-D bridge, run from source)
├── pyproject.toml, uv.lock   # uv environment (third-party dependencies only)
├── environment.yml           # Conda environment (installs requirements.txt)
├── requirements.txt          # pip dependencies (same set as pyproject.toml)
├── requirements-dev.txt      # + test tools
├── pytest.ini                # `pytest` from this folder runs every test
├── lelab/                    # customised LeLab: FastAPI backend + prebuilt web frontend
├── mecharm/                  # LeRobot robot adapter `lerobot_robot_mecharm` (MechArm270)
├── scripts/
│   ├── setup_system.sh       # one-time Ubuntu setup (video tools, OAK-D udev, serial access)
│   ├── oakd_bridge.py        # OAK-D Lite -> v4l2loopback webcam bridge (Linux, started by launch.sh)
│   ├── oakd_uvc_bridge.py    # OAK-D Lite as a native USB webcam via DepthAI UVC mode (Windows)
│   ├── ipu6_cameras.sh       # enable/disable/status of Intel IPU6 laptop cameras
│   └── sudo_askpass.sh       # desktop password prompt when launched without a terminal
├── tests/                    # launcher and adapter tests (lelab/tests has the app tests)
├── docs/screenshots/         # images used in this README
└── course/                   # course notebooks and robot model assets (separate env)
```

## Safety

- The **software stop is not an emergency stop** and cannot remove power. Keep the
  robot's power switch within reach whenever it is connected.
- **Releasing the servos** (the teleoperation button, or hand-guiding mode while
  recording) makes the arm **fall under its own weight**. Hold it first.
- **Policy rollout moves the arm autonomously.** With the home option on, it first
  moves to the home pose, with every joint at 0° and the arm pointing straight up.
  Keep the space around and above the arm clear.
- Turning the pump off (on connect, stop or exit) **releases a held object**.
- Keep people out of the workspace and use a safe landing surface.
- Use the local interface at `http://localhost:8000` only. Do not expose the port.

## Requirements

| | |
|---|---|
| OS | Ubuntu 24.04 (tested). See [macOS](#macos) for Apple Silicon and [Windows](#windows) for Windows 10/11; hardware workflows on these platforms remain untested. |
| Python | 3.12 (installed by uv/Conda for you) |
| Tools | `git`, and **either** [uv](https://docs.astral.sh/uv/) **or** Conda/Miniconda |
| GPU | Optional; an NVIDIA GPU makes training practical |
| Disk / network | ~10–15 GB (PyTorch + LeRobot); internet access during installation |
| Hardware | MechArm270 M5 over USB serial (`/dev/ttyACM0` on Linux, `/dev/cu.usbserial*` on macOS, `COM3` etc. on Windows), suction pump on the arm's IO; optional OAK-D Lite and/or USB webcams |

## Installation

### 1. Get the folder

Copy or clone this folder anywhere; all paths are relative to it.

```bash
cd IMEChackathon2026        # or whatever you named it
```

### 2. One-time system setup (needs sudo)

This step is for Ubuntu only. On a Mac, use the [macOS setup](#macos).

```bash
./scripts/setup_system.sh
```

This installs `ffmpeg`, `v4l-utils` and `v4l2loopback-dkms` (to expose the
OAK-D as a webcam). It also adds the OAK-D udev rule, and adds you to the
`dialout` group so the MechArm serial port opens without root. **Log out and
back in** if it says you were added to a group.

### 3. Python environment: pick one

Both options install only third-party packages: LeRobot (pinned to v0.6.0),
PyTorch, FastAPI, `pymycobot` and DepthAI. LeLab (`lelab/`) and the MechArm
adapter (`mecharm/`) are **not** installed. `launch.py` adds them to the Python
path, including for the training and inference subprocesses it starts.

**Option A: uv (recommended, locked versions)**

```bash
uv sync --locked                 # creates ./.venv from uv.lock (includes pytest)
```

**Option B: Conda**

```bash
conda env create -f environment.yml      # creates the "IMEChackathon" env
conda activate IMEChackathon
# optional test tools:
python -m pip install -r requirements-dev.txt
```

**Option C: plain venv + pip**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Change dependencies in **both** `pyproject.toml` (uv) and `requirements.txt`
(Conda/pip), then run `uv lock`.

### 4. Check the installation (optional)

```bash
uv run pytest          # or, in an activated Conda env:  pytest
```

If ROS is sourced in your shell, its pytest plugins interfere. Run
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest` instead.

## Launching LeLab

```bash
./launch.sh
```

It opens `http://localhost:8000` in your browser. Stop it with **Ctrl+C**.

For the four PlukPlay waypoint releases, use the
[local USB setup, powered first step and harvest commands](../docs/apple-picking/software.md#plukplay-on-this-mac).

**Which Python:** the active Conda environment if one is activated, otherwise
`./.venv`, otherwise `python3`.

**Camera setup (Linux):** before starting LeLab, `launch.sh` asks for your sudo
password once and then:

1. **Disables the Intel IPU6 laptop cameras.** Their ~29 `/dev/video*` nodes
   otherwise fill LeLab's camera range (it lists only `/dev/video0`–`9`). This
   lasts until reboot; restore them with `./scripts/ipu6_cameras.sh enable`.
2. **Bridges the OAK-D Lite**, if one is plugged in. It creates a virtual webcam
   at `/dev/video9` (label `OAKD-Virtual`) and streams the OAK-D colour camera
   into it (640×480, 30 fps) for as long as LeLab runs. In LeLab it is
   **camera index 9**.

You should see:

```
[cameras] IPU6 camera modules disabled.
[cameras] OAK-D webcam ready at /dev/video9 (camera index 9, "OAKD-Virtual").
[oakd] streaming OAK-D to /dev/video9
[cameras] OAK-D is streaming: choose camera index 9 in LeLab.
```

| Option / variable | Effect |
|---|---|
| `--no-camera-setup` | Start without touching cameras (no sudo) |
| `--no-open` | Don't open a browser |
| `OAKD_VIDEO_NR=9` | Index of the OAK-D virtual webcam (must be 0–9 for LeLab) |
| `OAKD_WIDTH` / `OAKD_HEIGHT` / `OAKD_FPS` | OAK-D stream format (default 640×480 @ 30) |
| `HF_LEROBOT_HOME` | Where datasets and training outputs are stored (default `~/.cache/huggingface/lerobot`) |

## Setting up the robot in LeLab

![Landing page](docs/screenshots/landing.png)

1. On the landing page, type a name (e.g. `MechArm270`) in the robot box and
   create it.
2. Click the **gear icon** next to the robot to open **Calibration**:
   - Set **Robot Model** to **MechArm270 M5** and **Port** to its serial port
     (usually `/dev/ttyACM0`; **Find** can detect it).
   - **Verify factory calibration**: confirm the robot uses its manufacturer
     calibration. "Set all six servo zero points" permanently rewrites the
     zeros; use it only in the exact manufacturer zero pose.
   - **Attached cameras**: add the cameras you will record with (e.g. the OAK-D
     at index 9) and give each a name (e.g. `standing_cam`). Policies are
     trained against these names.
   - **Teleoperation key mapping** (optional): choose your own keys for the six
     end-effector moves. The arm performs each move (3 × 5 mm) and you press the
     key you want for it; the arm then returns to its start pose. **Map keys**
     runs the wizard, and **Reset to default** restores W S A D Q E. The mapping
     is stored in your browser and applies to teleoperation and recording.

![Calibration page with the key-mapping wizard](docs/screenshots/calibration.png)

## Teleoperation

Select the robot and click **Teleoperation**, then confirm the safety
checkboxes. The page has three columns: the **live 3D model** (measured pose,
selected joint in green), the **controls**, and the **sensors** (joint angles
with limit gauges, pump and servos).

| Key | Action |
|---|---|
| **W / S**, **A / D**, **Q / E** (or your mapping) | End effector forward/back, left/right, up/down. In orientation mode: tilt forward/back, tilt left/right, turn |
| **R** | Switch WASD between **position** (5 mm steps, base frame, tool keeps its direction) and **orientation** (3° steps about the base axes, flange stays in place) |
| **1–6**, then **+ / −** | Select a joint and step it (1°) |
| **Z / X** | Smaller / bigger steps: ×0.25, ×0.5, ×1, ×2, ×3 (servo speed scales too) |
| **P** | Toggle the suction pump |
| **Esc** | Stop and return home |

Clicks and held keys repeat, and up to 8 commands queue; stale ones are dropped
after 2 s. **Release all** cuts servo torque, so you can move the arm by hand
(two-click confirm, so hold the arm first). **Enforce all** holds it where it
is. Steps that need too much joint motion are shrunk automatically. Steps near
full stretch or a joint limit are refused, with the reason shown in an amber
banner.

### Independent suction pump

On the home page, the MechArm robot card has separate **Pump on** and **Pump off**
buttons. They work without starting teleoperation. During teleoperation or
recording, the existing worker sends the pump command; otherwise LeLab briefly
opens the serial connection for pump IO only. Finish calibration or stop policy
inference before using these independent controls.

**Pump off** disables suction, opens the exhaust for one second, then returns
both outputs to their inactive levels. The **Last command** label reports only
what software sent; it is not a vacuum or motor sensor. The same independent
control is available through the [MCP tools](docs/MCP.md).

You can keep the dashboard open in multiple tabs. A browser lock limits active
robot control pages to one tab; a takeover ends the previous tab's session.

## Recording a dataset

1. On the landing page open the **Dataset** dropdown, choose **Create new
   dataset…**, select the **MechArm270**, and set the task text, number of
   episodes, episode/reset durations and cameras.
2. Choose **how you will move the robot**:
   - **Teleoperation**: servos enforced, you drive with the keyboard. The
     recorded *action* is the commanded joint target.
   - **Hand guiding**: servos released, you move the arm by hand. The recorded
     action is the *measured* joint position, and **P** still works for the
     pump. The arm goes limp as soon as the session connects: **hold it**.
3. Start. The recording page shows the episode timer, the same controls as
   teleoperation, the live model and, **if cameras are configured**, their live
   feeds under the model. You can switch control mode during the session.

![Recording page (the camera panel shows an example frame)](docs/screenshots/recording.png)

| Key | Action |
|---|---|
| **Space / →** | End the episode now, or skip the reset and start the next episode |
| **←** | Discard and re-record the current episode |
| **Esc** | Stop the session (saved episodes are kept) |

Each frame stores the 6 joint angles plus the pump state as
`observation.state` and `action`, plus the camera images. Datasets are saved
under `$HF_LEROBOT_HOME/<repo_id>`, using the `local/` namespace when you're not
signed in to Hugging Face. When the session ends you can upload the dataset to
the Hub.

## Training a policy

On the landing page click **Training**, pick the dataset and a policy type
(ACT is a good start), and start the job. Progress and checkpoints appear under
**Jobs**. Outputs go to `$HF_LEROBOT_HOME/outputs/train/<job>/`. Training runs
`lerobot-train` in a subprocess, so anything in
[Working directly with LeRobot](#working-directly-with-lerobot) applies.

## Running a policy on the robot

In a training job (or under **Jobs**), pick a checkpoint and click **Run on
robot**:

- **Robot**: choose which configured robot to run on (SO-101 or MechArm270).
  The window shows the robot type and serial port.
- MechArm only: confirm calibration and the clear workspace, and optionally
  **move to the home pose (all joints 0°) before starting** (on by default).
- **Cameras**: bind each camera name the policy was trained with to a camera.

During rollout the MechArm runs in **policy-control mode**:
- out-of-range targets are clipped to the joint limits;
- each step is limited to 2° from the measured pose;
- new joint targets are sent at most every 0.3 s and the firmware interpolates
  between them (streaming every 30 fps tick stalls the arm's serial replies);
- the pump switches on above 0.6 and off below 0.4;
- the arm stops if the measured pose drifts more than 15° from the command
  (blocked or collided).

A checkpoint whose action size doesn't fit the MechArm (6 joints, plus 1 for
the pump) is refused before anything moves. Logs are in
`~/.cache/huggingface/lerobot/inference_logs/`.

## Working directly with LeRobot

LeLab is a front end for LeRobot; you can do everything from the command line
too, for example to train a model LeLab does not offer. Activate your
environment (`source .venv/bin/activate` or `conda activate IMEChackathon`)
in this folder.

**Make the MechArm adapter visible to LeRobot.** LeRobot only discovers
`lerobot_robot_*` packages that are installed. For CLI use, install the adapter
in editable mode. This is optional: LeLab itself does not need it.

```bash
uv pip install -e ./mecharm          # Conda/pip:  python -m pip install -e ./mecharm
```

**Inspect a recorded dataset**

```bash
lerobot-dataset-viz --repo-id local/my_dataset --episode-index 0
```

**Train**

```bash
lerobot-train \
  --dataset.repo_id=local/my_dataset \
  --policy.type=act \
  --policy.device=cuda \
  --policy.push_to_hub=false \
  --steps=20000 --batch_size=8 --save_freq=2000 \
  --output_dir=outputs/train/act_my_dataset
```

`lerobot-train --help` lists every option. The built-in policy types in this
version are `act`, `diffusion`, `smolvla`, `pi0`, `pi05`, `pi0_fast`, `groot`,
`tdmpc`, `vqbet`, `xvla` and more.

**Run a trained policy on the MechArm** (what LeLab's *Run on robot* does):

```bash
lerobot-rollout \
  --strategy.type=base \
  --policy.path=outputs/train/act_my_dataset/checkpoints/last/pretrained_model \
  --robot.type=mecharm270 \
  --robot.port=/dev/ttyACM0 \
  --robot.id=mecharm270 \
  --robot.calibration_verified=true \
  --robot.allow_experimental_motion=true \
  --robot.pump_enabled=true \
  --robot.policy_control=true \
  --robot.home_on_connect=true \
  --robot.cameras="{standing_cam: {type: opencv, index_or_path: 9, width: 640, height: 480, fps: 30}}" \
  --task="Pick the cube and place it in the bowl" \
  --duration=60
```

Use the camera names and resolution the policy was trained with. Set
`pump_enabled=false` for policies trained without the pump (6-value actions).

**Add a new model (policy plugin).** LeRobot loads third-party policies from
installed packages named `lerobot_policy_<name>`, with this layout:

```
lerobot_policy_mypolicy/
├── pyproject.toml                    # name = "lerobot_policy_mypolicy"
└── lerobot_policy_mypolicy/
    ├── __init__.py                   # from .configuration_mypolicy import MyPolicyConfig
    ├── configuration_mypolicy.py     # @PreTrainedConfig.register_subclass("mypolicy")
    │                                 # class MyPolicyConfig(PreTrainedConfig): ...
    ├── modeling_mypolicy.py          # class MyPolicyPolicy(PreTrainedPolicy): ...
    └── processor_mypolicy.py         # def make_mypolicy_pre_post_processors(config, dataset_stats=None): ...
```

The names must follow this pattern:
- the config class must end in `Config`;
- the policy class is `<Model>Policy`, in `modeling_<name>.py`;
- the processor factory is `make_<name>_pre_post_processors`, in `processor_<name>.py`.

The quickest start is to copy a built-in policy, e.g.
`lerobot/policies/act/` in your environment's `site-packages`, and rename it.
Then:

```bash
uv pip install -e ./lerobot_policy_mypolicy
lerobot-train --policy.type=mypolicy --dataset.repo_id=local/my_dataset ...
lerobot-rollout --policy.path=<checkpoint>/pretrained_model --robot.type=mecharm270 ...
```

LeLab's Training page lists the built-in policies; train custom ones with the
CLI and run them with `lerobot-rollout` as above.

**Use the adapter from Python**

```python
from lerobot_robot_mecharm import MechArm270, MechArm270Config

robot = MechArm270(MechArm270Config(
    port="/dev/ttyACM0", calibration_verified=True,
    allow_experimental_motion=True, pump_enabled=True,
))
robot.connect()
print(robot.get_observation())          # joint1.pos ... joint6.pos, pump
robot.move_cartesian(axis=2, direction=1)   # 5 mm up (base frame)
robot.move_joint(joint_id=1, direction=-1)  # joint 1 by -1°
robot.disconnect()
```

## macOS

Create a fresh Python environment on the Mac. A `.venv` copied from Linux
contains Linux executables and absolute paths and cannot be reused; move it
aside before installing. The frontend is already built, so Node.js is only
needed when changing the frontend.

With Homebrew installed, run from this folder:

```bash
brew install uv ffmpeg git-lfs
GIT_LFS_SKIP_SMUDGE=1 uv sync --locked --no-dev
./launch.sh --no-open
```

Git LFS is needed if your Git configuration enables LFS filters. Skipping
its media downloads avoids fetching LeRobot's sample datasets and model assets;
the Python package still installs from the pinned commit.

Open `http://localhost:8000` yourself. Stop the server with **Ctrl+C** in its
terminal. `launch.sh` skips the Linux camera setup on macOS and requires no sudo.

For the MechArm, use **Find** in Calibration to select its `/dev/cu.*` USB
serial port. The default chooses a detected USB port when one is available.
For training on Apple Silicon, choose **MPS (Apple Silicon)** under the advanced
device settings, or **CPU** if a policy does not support MPS.

Standard USB webcams use macOS camera access; allow the app running Python
(such as Terminal or Codex) under **System Settings → Privacy & Security →
Camera** when prompted.

For the OAK-D Lite, use the native USB webcam bridge instead of Linux's
`/dev/video9` loopback device. Connect the camera using a USB 3 data cable and
approve **Allow accessory to connect** if macOS asks. In a separate terminal,
from this folder, run:

```bash
.venv/bin/python -u scripts/oakd_uvc_bridge.py --resolution 480p --wait
```

The bridge waits if the camera is not connected yet. Keep that process running
alongside LeLab. Once it reports `OAKD_UVC_READY`,
refresh LeLab's camera list and select **OAKD-Virtual**. Use **640×480 at
30 fps** in the camera settings. The camera's index is assigned by macOS, so
do not assume Linux's index 9. Stop the bridge with **Ctrl+C**; unplug and
reconnect the camera before using it with another DepthAI process if necessary.
The bridge loads a temporary pipeline and does not flash the camera's firmware.

Robot motion, recording and training have not been tested on this Mac.

## Windows

The application (web UI, teleoperation, recording, training, inference, 3D model)
runs on Windows 10/11. Only the Linux-specific camera plumbing differs. On Linux,
`launch.sh` disables the IPU6 cameras and bridges the OAK-D through v4l2loopback;
neither exists on Windows. On Windows you start LeLab with `launch.py` and, for the
OAK-D, run a small separate bridge that turns it into a real USB webcam.

> Windows support has not been tested on hardware yet. Report what you find.

### 1. Install

1. Install [Git](https://git-scm.com/download/win) and **either**
   [uv](https://docs.astral.sh/uv/getting-started/installation/)
   (`powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`) **or** Miniconda.
2. **MechArm USB-serial driver:** plug the arm in and check **Device Manager →
   Ports (COM & LPT)**. If no `COM` port appears, install the USB-serial driver
   (CP210x or CH340/CH9102, from Elephant Robotics or the chip vendor).
3. Create the environment, in PowerShell from the project folder:

   ```powershell
   uv sync --locked
   ```

   With Conda: `conda env create -f environment.yml`, then
   `conda activate IMEChackathon`.
4. **GPU training (optional):** the PyTorch installed from the lock is
   **CPU-only on Windows**. For an NVIDIA GPU, install the CUDA build. Pick the
   CUDA version matching your driver at [pytorch.org](https://pytorch.org/get-started/locally/):

   ```powershell
   uv pip install --python .venv\Scripts\python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu128
   ```

   `uv sync` reverts to the CPU build, so repeat this after every sync.

`scripts/setup_system.sh` and `scripts/ipu6_cameras.sh` are Linux-only and not
needed on Windows. Windows needs no udev rule and has no IPU6 problem.

### 2. Make the OAK-D a webcam (optional)

Run this in its own PowerShell window and **leave it running** while you use LeLab:

```powershell
uv run python scripts/oakd_uvc_bridge.py --resolution 480p
# Conda:  python scripts\oakd_uvc_bridge.py --resolution 480p
```

It uses DepthAI's **UVC mode**: the OAK-D re-enumerates as a standard USB webcam
named **OAKD-Virtual**, with no drivers or virtual-camera software needed. You
should see `OAK-D is now a USB webcam named "OAKD-Virtual"`. The first time,
Windows may take a few seconds to install its generic webcam driver.

| `--resolution` | Webcam size | Use when |
|---|---|---|
| `480p` | 640×480 (center-cropped to 4:3) | Matching datasets/policies recorded with the Linux bridge (640×480) |
| `720p` (default) | 1280×720 | Wider field of view |
| `1080p` | 1920×1080 | Full resolution (heavier datasets) |

Use the same camera name and resolution for recording and for running a policy
that was trained on those recordings. Stop the bridge with Ctrl+C, and close it
before using the OAK-D in another program. Use a USB 3 port.

### 3. Launch

In a second PowerShell window:

```powershell
uv run python launch.py
# Conda:  python launch.py      (or:  .venv\Scripts\python.exe launch.py)
```

It opens `http://localhost:8000`. `launch.sh` isn't used on Windows, and
`launch.py` does no camera setup.

### 4. Differences while using LeLab

- **Serial port:** on the Calibration page, set **Port** to the COM port (e.g.
  `COM3`); **Find** can detect it. On the CLI: `--robot.port=COM3`.
- **Cameras:** LeLab lists Windows cameras by name. Choose **OAKD-Virtual** for
  the OAK-D, or your USB webcams, and give each the name your policy expects
  (e.g. `standing_cam`). For the OAK-D, set the size the bridge uses.
- **Data location:** `%USERPROFILE%\.cache\huggingface\lerobot` by default.
  Change it with `setx HF_LEROBOT_HOME D:\lerobot`, then open a new terminal.
- **LeRobot CLI:** the same commands as above, in PowerShell. Replace the `\`
  line continuations with backticks (`` ` ``), or put the command on one line.
- **Tests:** `uv run pytest`. The tests that call `bash` are skipped when bash
  isn't installed.

## Configuration reference

**`MechArm270Config`** (`mecharm/lerobot_robot_mecharm/config.py`, all
available as `--robot.<field>` on the LeRobot CLI):

| Field | Default | Meaning |
|---|---|---|
| `port` | (required) | Serial port, e.g. `/dev/ttyACM0` |
| `baudrate` | `115200` | Serial speed |
| `speed` | `5` | Servo speed 1–10 (scaled by the step-size level, capped at 10) |
| `max_relative_target` | `2.0` | Maximum joint change per command, degrees (≤ 2) |
| `calibration_verified` | `false` | Must be `true` to connect (confirms manufacturer calibration) |
| `allow_experimental_motion` | `false` | Must be `true` to move |
| `pump_enabled` | `false` | Expose the suction pump as an action/observation |
| `policy_control` | `false` | Policy-rollout mode (clip, step from measured pose, pump threshold, `pump.pos` name) |
| `home_on_connect` | `false` | Move to all-zero joints after connecting |
| `policy_command_interval_s` | `0.3` | Policy-control mode: minimum time between joint commands (faster streaming makes the firmware stall serial reads) |
| `cameras` | `{}` | LeRobot camera configs |

**Joint limits** (degrees, enforced by the adapter): J1 ±160, J2 −75…90,
J3 −175…45, J4 ±155, J5 ±100, J6 ±179.9.

**Firmware notes** (MechArm270 firmware 1.3, measured):
- it never acknowledges `SEND_ANGLES`, so commands are written without waiting;
- it has no on-board inverse kinematics, so Cartesian steps are solved in Python
  (`mecharm/lerobot_robot_mecharm/kinematics.py`, from the course URDF);
- loaded joints sag about 1°, so steps are taken from the commanded setpoint.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `depthai is missing` | Re-create the environment (it is a dependency), or `uv pip install --python <your python> "depthai<3"` |
| OAK-D not in LeLab's camera list | Check the `[cameras]` lines: IPU6 must be disabled and the OAK-D webcam must be index 0–9 |
| `No OAK-D found on USB` | Replug it; run `lsusb` (vendor `03e7`); run `./scripts/setup_system.sh` once |
| Serial port permission denied | `./scripts/setup_system.sh`, then log out/in (adds you to `dialout`) |
| Launcher stops with `[launch] ERROR … line N` | The line shows which step failed; re-run from a terminal so sudo can ask for the password |
| Port 8000 already in use | Another LeLab is running; stop it (Ctrl+C in its terminal) first |
| Inference exits with code 1 | Read the log in `~/.cache/huggingface/lerobot/inference_logs/`; check the robot type and camera names match the checkpoint |
| Cartesian step "near full stretch or a singularity" | Move joints 2/3 back towards a bent elbow with the joint controls, then retry |
| `pytest` fails on import of ROS/launch modules | `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest` |
| Windows: no `COM` port for the MechArm | Install the USB-serial driver (CP210x or CH340/CH9102); replug |
| Windows: `OAKD-Virtual` not in LeLab | Keep `oakd_uvc_bridge.py` running, wait a few seconds after it reports ready, then reload LeLab's camera list; use a USB 3 port |
| Windows: training is slow / `cuda` unavailable | The default PyTorch is CPU-only on Windows; install the CUDA build (see [Windows](#windows)) |

## Architecture and status

```mermaid
flowchart LR
    U[Operator] --> L[launch.sh / launch.py]
    L -->|sudo| CAM[IPU6 off + v4l2loopback]
    L --> B[oakd_bridge.py] -->|/dev/video9| CAM
    L --> UI[LeLab web UI :8000]
    UI --> TELEOP[Teleoperation / Recording]
    UI --> TRAIN[lerobot-train]
    UI --> ROLL[lerobot-rollout]
    TELEOP --> A[lerobot_robot_mecharm adapter]
    ROLL --> A
    A --> K[Python IK / kinematics]
    A -->|pymycobot serial| R[MechArm270 + pump]
    TELEOP --> D[(LeRobot dataset)]
    D --> TRAIN --> P[(Policy checkpoint)] --> ROLL
```

**Verified so far:**
- automated tests (about 330, run with simulated devices) for the adapter, the
  launcher, teleoperation, recording, rollout and the camera bridge lifecycle;
- on the real arm: joint steps, the setpoint/no-creep behaviour and Cartesian
  steps, as well as the IK model against the robot's own position reading.

**Not yet validated on hardware:**
- hand-guided recording;
- policy rollout end to end, including homing;
- the key-mapping wizard;
- the OAK-D bridge streaming (Linux loopback bridge and the Windows UVC bridge);
- the Windows setup as a whole.

Use them supervised. The `course/` notebooks use their own older environment
(`course/harvesting_env.yml`).
