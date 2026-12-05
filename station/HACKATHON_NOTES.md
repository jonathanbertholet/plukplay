# Hackathon handoff notes (Apple Picking, imec & WUR)

Context for anyone (or any Claude session) picking this up on the station laptop.
Source docs: `Attendees_guidelines.pdf`, `Apple_Picking_Hackathon_Challenge_Introduction.pdf`,
the Notion "Hackathon day Brief", and the Luma event page.

## Event
- Benelux Robotics Hackathon, imec / Holst Centre, High Tech Campus 31, Eindhoven.
- Thu 3 Dec 2026: day ends by 16:00. Fri 4 Dec: 08:30–15:00. No overnight stay at the venue.
- Mentors: Alberto Zafra Navarro, Bas Boom, Michele Carlo La Greca (imec OnePlanet / WUR).

## Task
Teach the MechArm270 M5 (suction gripper) to pick apples from an artificial tree while
leaving pears and oranges in place. Fruit is attached magnetically.
**Learning from Demonstration is required**, even if you also use detection or 3D coordinates.

## Judging criteria (in brief order)
1. **Successful apple picks**: how many apples are picked.
2. **Selective picking**: pears and oranges stay on the tree.
3. **Reliability across tree positions**: picks still work with the tree in different reachable positions.
4. **Learning from demonstrations**: what the robot learned from the human demos and how you got it working on the arm (the story/presentation).

The brief also mentions an **existing demonstration dataset recorded in a different environment**
("explore transfer"). It is not in this repo; ask a mentor (likely in the 8.5 GiB SharePoint zip).

## Station hardware and inventory
2 USB-C cables, 3 3D-printed boxes, base plate, MechArm270 M5, artificial tree, vacuum pump,
camera (OAK-D Lite) + cable, grid. **Count at the start and end of every session; a missing item
means disqualification.** One person reads the list, another counts.

## Bring-up checklist
1. Power at the base, switch on.
2. On the arm screen: miniRoboFlow → Transponder → OK → Basic Transponder → USB UART → OK.
   Connect test must show **"Atom: ok"**. Keep that screen open the whole time.
3. USB-C next to the screen → laptop.
4. Suction tool: 5 Lego pins (2 on the arm aligned with the final-axis zero mark, 3 on the tool).
   Pump wires to GND, 5V, G2, G5 on the base.
5. Roles: Security Supervisor (holds the arm when servos release / unplugging) and Robot Controller.

## Ubuntu software setup
```bash
cd IMECHackathon2026
chmod +x launch.sh scripts/setup_system.sh
./scripts/setup_system.sh        # log out/in if added to dialout
uv sync --locked
./launch.sh                      # http://localhost:8000, Ctrl+C to stop
```
Note: the mentor-built `.venv` in `IMECHackathon2026Main/` is Linux x86_64 with absolute
paths to `/home/alberto/...`; run a fresh `uv sync --locked` instead of copying it.

LeLab robot config: model **MechArm270 M5**, port `/dev/ttyACM0`, verify factory calibration
(do NOT rewrite servo zeros), camera **OAKD-Virtual index 9, 640×480, 30 fps**, name `standing_cam`.
Recording and rollout must use the same camera name and resolution.

## Plan
### Day 1 (until 16:00)
1. Station bring-up + inventory (~30 min).
2. **End-to-end smoke test with tiny data (~45 min):** record 3 episodes, train ~500 steps,
   Run on robot. Rollout and homing are untested on hardware, so find problems early.
3. Fix the camera mount; never move it afterwards.
4. Record ~50 clean episodes (~2.5 h):
   - Mark 4–6 tree positions on the grid, ~10 episodes each (judging criterion 3).
   - Pears and oranges always on the tree, including next to apples (criterion 2).
   - One apple per episode: approach, P (pump on), retract, drop in box, P (pump off).
     Make pump on/off clear: rollout switches at >0.6 on, <0.4 off.
   - Same task text every episode, e.g. "Pick the apple and place it in the box".
   - Try hand guiding early (faster than keyboard, but untested on hardware; hold the arm).
   - Discard bad episodes with ←.
5. Start ACT training before 16:00 on something that keeps running overnight
   (laptop with NVIDIA GPU taken home, or HF cloud job). Push the dataset to the Hub as backup.

### Day 2 (until 15:00)
- Morning: roll out at each tree position; log apples picked / wrong fruit / misses per position.
- Midday: 10–20 targeted demos for the failures, short fine-tune.
- From ~13:30: freeze. Rehearse the demo and the criterion-4 story
  (data collected, variation, failures seen, fixes).

## Known risks
- Untested on hardware: policy rollout end to end (incl. homing), hand-guided recording,
  key-mapping wizard, OAK-D bridge streaming.
- Software stop is not an emergency stop: keep the power switch in reach.
- Releasing servos / hand guiding drops the arm: hold it first.
- Import cycle in the backend: `lelab/lelab/record.py`, `teleoperate.py`, `rollout.py` (refactor only if it bites).
