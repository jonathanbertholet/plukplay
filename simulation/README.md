# ElRobot in MuJoCo

Native macOS MuJoCo 4.1 viewer with the ElRobot follower, a table, a free orange
object and a green target zone. This is a standalone simulation; it has no
Station connection and sends no physical robot commands.

The viewer exposes [local simulator-only MCP tools](MCP.md). The connection was
established by reading its paused state; joint moves, physics stepping, image
capture and other mutating tools have not been exercised as separate tests.

## Open

Double-click [Start MuJoCo.command](../tools/launchers/Start%20MuJoCo.command) under `tools/launchers/`. The viewer starts
paused so you can explore the model. Open **Control** on the right for the eight
position-target sliders. Joint targets are in radians; slider 08 runs from open
to closed jaws.

| Control | Action |
|---|---|
| Mouse drag / wheel | Orbit / zoom the native 3D view |
| P or Space | Run or pause physics |
| R | Reset the whole scene and pause |
| B | Set the ready-pose targets |
| H | Set the upright-pose targets |
| O / C | Open / close the simulated jaws |
| N | Reset the orange object |
| Close window | Stop the simulator |

While paused, sliders directly pose the robot. While running, the eight PD
position actuators drive it with gravity and contacts. The free object has
mass and can interact with the table and jaws. There is no automatic pick-and-
place policy; move the arm using the sliders. Use [Stop MuJoCo.command](../tools/launchers/Stop%20MuJoCo.command) if
you need to stop the viewer from outside its window.

## Model construction

`build_scene.py` derives MJCF from the official checked-out
`hardware/elrobot/simulation/elrobot_follower.urdf` and STL meshes:

- Preserves link frames, visuals, axes, angular/linear limits and link masses.
- Converts URDF RPY rotations to MuJoCo quaternions.
- Couples both jaw slides to motor 08 using the URDF's mimic ratios.
- Infers inertias from collision geometry instead of the CAD inertial frames.
- Uses mesh collision hulls, with box approximations for the jaw contacts.
- Excludes always-touching bracket/gear pairs and servo-housing self contacts;
  servo housings still interact with the table and object.
- Adds eight position controllers, a fixed base, tabletop, free object and target.

The generated scene is `data/mujoco/elrobot_scene.xml`; it references the local
mesh assets in the NormaCore checkout. The launcher rebuilds it at startup.
The viewer uses the required `mjpython` launcher on macOS.

## Scope

This is a URDF-derived practice simulation. Controller gains, friction, contact
geometry and inertias are approximations, not parameters identified from your
physical arm. It is not a calibrated digital twin or proof that a simulated
grasp will work on hardware. Adjust those parameters and compare against real
measurements before relying on physical accuracy.

Installation, scene construction and launch are performed as requested.
Automated tests, separate functional checks and GUI interaction are left to you.

## Install on another checkout

1. Put the NormaCore checkout at `../norma-core` relative to this repository,
   or set `EMBODIED_ROOT` to the prepared setup folder containing it.
2. From this directory: `uv sync --frozen --python 3.12`.
3. Use the root-level launcher.

Sources: [ElRobot](https://github.com/norma-core/norma-core/tree/main/hardware/elrobot/simulation),
[MuJoCo Python](https://mujoco.readthedocs.io/en/stable/python.html),
[MuJoCo model format](https://mujoco.readthedocs.io/en/stable/modeling.html).
