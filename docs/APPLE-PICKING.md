# Apple Picking quick start

The [project knowledge base](apple-picking/README.md) is the main guide for the
imec and WUR challenge. The supplied robot is **MechArm270 M5** with a suction
pump and OAK-D Lite camera, using customized LeLab on **LeRobot v0.6.0**.

## First working loop

1. Assign the Security Supervisor and Robot Controller. Count the [station
   inventory](apple-picking/templates/inventory.md) at the session start.
2. Follow the [physical setup](apple-picking/equipment.md), including the tool
   orientation, pump wiring, and robot's **Transponder → USB UART → Atom: ok**
   screen. Keep that screen open during communication.
3. Prepare the complete bundle's own environment with the [software
   guide](apple-picking/software.md). On a prepared laptop, start LeLab from
   `IMECHackathon2026` with `./launch.sh --no-open`, then open
   [LeLab](http://localhost:8000) yourself. macOS and Windows require their
   documented camera path; Linux camera index 9 is not universal.
4. Create the saved robot, verify factory calibration, and assign the actual
   serial device and stable camera mapping. Fill the [station
   record](apple-picking/templates/station.md).
5. Have the team record and review one complete apple pick before collecting a
   batch. Follow [demonstrations and training](apple-picking/learning.md) through
   a compatible checkpoint and a supervised rollout.
6. Log apple deposit, distractor disturbance, cycle time, interventions, and the
   first failed phase in an [attempt record](apple-picking/templates/attempt.md).
   Improve one observed failure at a time.

The software stop is not an emergency stop. Support the arm before servo release
or unplugging; pump-off can release held fruit. Read the [operating
reference](apple-picking/operations.md), including the difference between stopping
teleoperation and moving to the physical home pose.

## Optional Northstar notes console

From the Northstar root:

```bash
./"Start Foundation.command" --event-notes
```

Open [the notes console](http://127.0.0.1:8780) yourself. It records phases and
outcomes locally under `data/foundation/apple/`. It does not automatically read
LeLab cameras, robot state, or pump feedback. [Software boundaries and optional
feedback bridge](apple-picking/software.md)

## Planning and earlier preparation

Use the [team workflow](apple-picking/workflow.md) and [open
decisions](apple-picking/decisions.md) for responsibilities, scoring questions,
compute access, and the final demonstration. The supplied materials establish
the MechArm stack; they do not establish a Jetson requirement.

The [ElRobot pilot](../pilot/README.md), [MuJoCo simulation](../simulation/README.md),
and [Jetson deployment preparation](../deploy/README.md) belong to the earlier
ElRobot rehearsal. Keep their geometry, gripper, and dataset assumptions separate
from this challenge.
