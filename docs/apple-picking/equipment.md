# Apple Picking equipment and physical setup

Use the provided station as a fixed recording environment. Keep the arm, tree, camera, and collection boxes in recorded positions so that demonstrations and policy attempts describe the same task.

## Station inventory

The organizer's inventory requires the following counts at the start and end of every session. Use the [session inventory template](templates/inventory.md) for counts, initials, and mentor handover. [Attendee guide, page 3](../../IMECHackathon2026/Attendees_guidelines.pdf)

| Item | Expected quantity |
| --- | --- |
| USB-C cables | 2 |
| 3D-printed boxes | 3 |
| Base plate | 1 |
| MechArm270 M5 | 1 |
| Artificial tree | 1 |
| Vacuum pump | 1 |
| Camera and its cable | 1 set |
| Grid | 1 |

Locate the camera mount, robot power supply, suction cup, tube, and mounting pins as part of assembly. The guide specifies five Lego pins for the tool mount; these accessories are not separate rows in its inventory table. Confirm the fruit pieces and how they attach to the tree with a mentor.

One person reads the list while another counts. Report missing or damaged items before continuing. The attendee guide states that missing materials at session end result in immediate team disqualification; a mentor verifies the end count.

## Laptop and compute needs

Bring a laptop, charger, the appropriate USB data connections, internet access for installation, and 10–15 GB free for the base environment, with additional space for recordings and checkpoints. The supplied software uses Python 3.12 and either uv or Conda. Ubuntu 24.04 is the documented tested platform. Local macOS and Windows support is described in the [station README](../../IMECHackathon2026/README.md), with hardware limitations noted there.

An NVIDIA GPU is useful for training. Confirm whether the event supplies training compute, how the team obtains access, and where inference will run. A Jetson is not part of the challenge's stated station inventory. [Slides, pages 7 and 10](../../IMECHackathon2026/Apple_Picking_Hackathon_Challenge_Introduction.pdf)

## Assemble the station

Use the [complete station photos, attendee guide page 2](../../IMECHackathon2026/Attendees_guidelines.pdf), and the [tool and wiring photos, pages 10–11](../../IMECHackathon2026/Attendees_guidelines.pdf) as the assembly references. Ask a mentor to resolve uncertain orientation or wiring before powering the system.

1. Position the arm, tree, grid, camera mount, and boxes on the base plate according to the supplied reference. Keep cables and the suction tube clear of the motion area.
2. Mount the suction tool using five pins: two on the manipulator aligned with the final-axis zero indicator, and three on the tool. Join the parts in the orientation shown in the photos. The physical tool must match the robot model's orientation.
3. With power disconnected, match the labeled pump connections **GND, 5V, G2, G5** to the MechArm base. Follow the connector labels and photos rather than guessing from wire color.
4. Establish a safe landing surface beneath the working area. Keep the power switch reachable and the space above the arm clear for any all-zero home movement.

## Bring up robot communication

The attendee guide gives this sequence on pages 4–5:

1. Connect the robot's power supply at the base and switch the MechArm on.
2. On the robot screen, open **miniRoboFlow → Transponder → OK**.
3. Choose **USB UART → OK**. The Connect test screen must show **Atom: ok**.
4. Leave that screen open while the computer communicates with the arm.
5. Connect the data cable to the port beside the screen and to the laptop. Record the detected serial port in the station record.

## Freeze the scene for recording

Proposed team practice: photograph the setup and record the arm base, tree position, box position, camera pose, lighting, target location, distractor locations, and starting arm pose. Use grid coordinates or a labeled photo so another teammate can reset it.

Start with one reachable apple and a fixed destination, subject to the mentor's rules. Introduce variation deliberately after completing the first loop. If the camera, suction tool, calibration, or box position changes, create a new setup revision and identify which recordings use it. Keep the full approach, contact, detachment, and deposit visible.

## Information to capture before recording

Fill in the [station record](templates/station.md) with the actual USB port, saved robot name, factory-calibration confirmation, camera device and stable name, image size, frame rate, pump setting, layout revision, stop procedure, and responsible people. These values belong to the physical station; example ports and camera indices are not proof of its configuration.
