# Handoff brief: set up the MechArm apple-picking station on this Windows laptop

You are helping a team at the **Benelux Robotics Hackathon, Challenge 2 (imec & WUR): Apple Picking**, 3–4 Dec 2026. We started setup on another Windows laptop and are moving to this one. Everything below was verified there. Your job: get this laptop to the point where LeLab is running, the arm answers, and the team can teleoperate it.

> Also read `HACKATHON_NOTES.md` in this repo: it has the judging criteria, schedule and event details from the Notion brief.
> This brief lives in the git repo, but run the software from the **mentors' zip bundle** (see "Which folder to use"). Copy this file there if that helps.

## The challenge in one paragraph
Teach an **Elephant Robotics MechArm270 M5** (suction pump instead of a gripper) to pick **apples** off a wooden toy tree and drop them in 3D-printed boxes, **leaving pears and oranges on the tree**, using imitation learning: record human demonstrations → train a policy (ACT is a good start) → run it on the arm. The camera is an **OAK-D Lite**. The software is a customised **LeLab** web UI on **LeRobot v0.6.0** with a MechArm adapter. The mentors' bundle includes `Attendees_guidelines.pdf` and `Apple_Picking_Hackathon_Challenge_Introduction.pdf`: read them, plus `README.md`.

## Which folder to use
This laptop has two copies:
- the **mentors' zip bundle** (`IMEChackathon2026`, ~9 GB): **use this one**;
- a git clone of the same code: ignore it.

We compared them file by file. The code is identical, but the zip also has the brief PDFs and some 3D mesh files the git copy lacks. Most of the zip's 9 GB is a **`.venv` built on a mentor's Linux machine** (`pyvenv.cfg` says `home = /home/alberto/...`). **It does not work on Windows** and must be rebuilt (step 2).

Do not use WSL. The arm can be passed through with usbipd, but the OAK-D bridge needs the `v4l2loopback` kernel module, which WSL's kernel doesn't have, so there's no camera.

## Step 1: check tools
```powershell
foreach ($c in 'git','uv','python','nvidia-smi') { "{0,-11} {1}" -f $c, (Get-Command $c -ErrorAction SilentlyContinue).Source }
```
If `uv` is missing: `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`, then open a new terminal.
If `nvidia-smi` exists, the laptop has an NVIDIA GPU; see "Training on GPU" below. The previous laptop had none.

## Step 2: build the Python environment (in the zip folder)
```powershell
cd <path to the unzipped IMEChackathon2026 folder>   # the one containing launch.py, pyproject.toml, lelab\, mecharm\
uv sync --locked
```
This replaces the Linux `.venv` with a Windows one and downloads Python 3.12, PyTorch, LeRobot and the rest (several GB; needs internet). If it says `No pyproject.toml found`, you're in the wrong folder.
Verify:
```powershell
uv pip list --python .venv\Scripts\python.exe | Select-String '^(lerobot|torch |pymycobot|depthai|pygrabber) '
```
Expected: lerobot 0.6.0, torch 2.11.x, pymycobot 3.9.7, depthai 2.34.x, pygrabber 0.2.

## Step 3: USB driver for the arm (CH9102 chip)
The guide says to install **"M5 New Basic Driver → SER Windows"** from elephantrobotics.com/en/downloads (run as administrator → INSTALL). **On our laptop the installer reported "driver pre-install failure", but that didn't matter.** Windows' built-in `usbser.inf` driver handled the arm fine. So:
1. Try the installer once. If it errors, move on.
2. Plug the arm in (after step 4) and check:
```powershell
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_1A86&PID_55D4' } | Select-Object Status, FriendlyName, InstanceId
```
It shows up either as `USB-Enhanced-SERIAL CH9102 (COMx)` (WCH driver) or as `USB Serial Device (COMx)` (Windows driver); **both work**. Note the COMx. The `Standard Serial over Bluetooth link` ports are not the arm.
If it has a yellow warning icon or no COM port, Windows 11 "Memory integrity" may be blocking the driver. Tell the user, and don't change security settings yourself.

## Step 4: bring the robot online (physical; the user does this)
1. Mount the suction cup: two Lego pins on the arm, aligned with the zero mark on the last joint, and three on the tool; press together. Wire the pump to **GND, 5V, G2, G5** on the base.
2. Power on. On the arm's screen: **miniRoboFlow → Transponder → USB UART → OK** until it shows **"Atom: ok"**. **Leave that screen open** the whole session.
3. USB-C from the port beside the screen to the laptop.

## Step 5: read-only communication test
This doesn't move the arm. Replace `COM9` with the port from step 3:
```powershell
.venv\Scripts\python.exe -c "from pymycobot import MechArm270; import time; m=MechArm270('COM9',115200); time.sleep(0.5); print('power', m.is_power_on()); print('angles', m.get_angles()); print('fw', m.get_system_version())"
```
Last time: `power 1`, `fw 1.3`, angles `[92.63, -62.66, 148.53, -3.77, 75.49, -170.24]`.

### Known issue: J3 out of range
**J3 read 148.5°, but the adapter allows −175…45**, and it rejects *every* motion command, even single-joint steps, if any joint target is out of range (`mecharm/lerobot_robot_mecharm/mecharm270.py`, `_command_joints`). The arm is probably folded from packaging. Fix it in LeLab Teleoperation (step 7):
1. The Security Supervisor holds the arm.
2. Click **Release all**; this works regardless of limits.
3. Gently move the arm toward upright (home pose is all joints 0°).
4. Click **Enforce all**.

Joint limits: J1 ±160, J2 −75…90, J3 −175…45, J4 ±155, J5 ±100, J6 ±179.9. If the arm *looks* upright but J3 still reads ~148°, it's a calibration problem: **get a mentor**, and never click "Set all six servo zero points".

## Step 6: camera (OAK-D Lite)
Plug it into a **USB 3** port. In its own terminal, leave this running:
```powershell
uv run python scripts/oakd_uvc_bridge.py --resolution 480p
```
Wait for `OAK-D is now a USB webcam named "OAKD-Virtual"`. Use 480p (640×480) to match the mentors' setup.

## Step 7: launch LeLab
In a second terminal, in the same folder:
```powershell
uv run python launch.py
```
It opens http://localhost:8000. Use `launch.py`, not `launch.sh`, which is Linux-only. Never expose port 8000.
In the UI:
1. Create robot `MechArm270` and open its gear icon.
2. Set **Model** to MechArm270 M5 and **Port** to the COM port.
3. Tick **Verify factory calibration**.
4. Under Attached cameras, add `OAKD-Virtual` at 640×480 and name it **`standing_cam`**. Keep the name and resolution identical for recording and rollout.

Then **Teleoperation**: W/S/A/D/Q/E move the tool 5 mm, R switches to orientation, 1–6 then +/− steps a joint, Z/X changes step size, P toggles the pump, Esc stops.

## Safety (the team will be judged on it)
- The software stop is **not** an emergency stop; keep the arm's power switch in reach.
- **Release all** or hand-guiding mode makes the arm **fall**: hold it first.
- Turning the pump off drops the fruit.
- Policy rollout moves autonomously and first goes to the all-zero (straight up) pose: clear the space.
- Roles: a **Security Supervisor** holds the arm when servos are released or it's unplugged; the **Robot Controller** drives.
- **Inventory:** 2 USB-C cables, 3 boxes, base plate, arm, tree, pump, camera + cable, grid. A missing item at session end means **disqualification**.

## Training on GPU (only if `nvidia-smi` exists)
The locked PyTorch is CPU-only on Windows. Install the CUDA build after every `uv sync`:
```powershell
uv pip install --python .venv\Scripts\python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu128
```
Without a GPU, keep training runs small (few steps), or ask the mentors for a GPU machine.

## Where things live
- Arm adapter: `mecharm/lerobot_robot_mecharm/` (`mecharm270.py`, `kinematics.py`, `config.py`)
- LeLab backend: `lelab/lelab/` (`teleoperate.py`, `record.py`, `rollout.py`, `train.py`)
- Datasets and checkpoints: `%USERPROFILE%\.cache\huggingface\lerobot`

## Done when
The arm answers on its COM port, J3 is within limits, LeLab Teleoperation moves the arm with the keyboard, the pump toggles with P, and the `standing_cam` feed shows in LeLab. Then the team records short, clean demonstrations (Dataset → Create new dataset) and starts a small ACT training run.
