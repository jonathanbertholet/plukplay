"""Pure-numpy MechArm270 M5 kinematics for small Cartesian teleoperation steps.

MechArm270 firmware 1.3 does not answer SOLVE_INV_KINEMATICS (pymycobot returns -1
even for the current pose), so Cartesian steps are solved here instead.

The model is the joint chain from ``course/scripts/xacro/mecharm_270_m5`` (the URDF
the course uses with roboticstoolbox), ending at the link6 flange. Checked against
the robot's own ``get_coords`` reading, it agrees to about 10 mm in absolute terms
with matching axes and signs. That is enough for small *relative* steps: the step
is computed from the model's Jacobian at the measured joint angles, so absolute
model error only slightly skews the direction of a 5 mm move.
"""

import numpy as np

# (xyz [m], rpy [rad]) of each revolute joint origin; every joint rotates about z.
_JOINT_ORIGINS = (
    ((0.0, 0.0, 0.1), (0.0, 0.0, 0.0)),
    ((0.0, 0.0, 0.038), (-1.5708, 0.0, 0.0)),
    ((0.0, -0.1, 0.0), (0.0, 0.0, 0.0)),
    ((0.108, -0.005, -0.001), (0.0, 1.5708, 0.0)),
    ((-0.001, 0.0, 0.0), (0.0, -1.5708, 0.0)),
    ((0.06, 0.0, 0.0), (0.0, 1.5708, 0.0)),
)


def _rpy(roll, pitch, yaw):
    cr, sr = np.cos(roll), np.sin(roll)
    cp, sp = np.cos(pitch), np.sin(pitch)
    cy, sy = np.cos(yaw), np.sin(yaw)
    return np.array(
        [
            [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr],
        ]
    )


def _origin(xyz, rpy):
    transform = np.eye(4)
    transform[:3, :3] = _rpy(*rpy)
    transform[:3, 3] = xyz
    return transform


_ORIGINS = tuple(_origin(xyz, rpy) for xyz, rpy in _JOINT_ORIGINS)


def joint_frames(joints_deg):
    """Return the six base-to-link transforms in joint order."""
    frames = []
    transform = np.eye(4)
    for origin, angle in zip(_ORIGINS, np.radians(joints_deg), strict=True):
        c, s = np.cos(angle), np.sin(angle)
        rotation = np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        transform = transform @ origin @ rotation
        frames.append(transform)
    return np.stack(frames)


def forward_kinematics(joints_deg):
    """Return the 4x4 base-to-flange transform (metres) for joint angles in degrees."""
    return joint_frames(joints_deg)[-1]


def _pose_error(transform, target_position, target_rotation, full_orientation=False):
    """Position error plus orientation error.

    By default only the tool axis (flange z) pointing is constrained: spin about
    the tool axis does not matter for the suction pump, and constraining it adds
    singularities and needless joint-6 motion. Rotation steps constrain the full
    orientation so that every rotation axis (including spin) is honoured.
    """
    position_error = target_position - transform[:3, 3]
    if full_orientation:
        rotation = transform[:3, :3]
        orientation_error = 0.5 * sum(
            np.cross(rotation[:, i], target_rotation[:, i]) for i in range(3)
        )
    else:
        orientation_error = np.cross(transform[:3, 2], target_rotation[:3, 2])
    return np.concatenate([position_error, orientation_error])


def _axis_angle(axis, angle_rad):
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    skew = np.array(
        [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]]
    )
    return np.eye(3) + np.sin(angle_rad) * skew + (1 - np.cos(angle_rad)) * skew @ skew


def _jacobian(joints_rad, target_position, target_rotation, full_orientation, eps=1e-6):
    base = _pose_error(
        forward_kinematics(np.degrees(joints_rad)),
        target_position,
        target_rotation,
        full_orientation,
    )
    columns = []
    for index in range(6):
        perturbed = joints_rad.copy()
        perturbed[index] += eps
        error = _pose_error(
            forward_kinematics(np.degrees(perturbed)),
            target_position,
            target_rotation,
            full_orientation,
        )
        columns.append(-(error - base) / eps)
    return np.stack(columns, axis=1)


def solve_cartesian_step(
    joints_deg,
    offset_mm,
    *,
    tool_frame=False,
    rotation_deg=None,
    iterations=30,
    damping=0.01,
    position_tolerance_m=2e-4,
    rotation_tolerance_rad=5e-3,
):
    """Joint angles (degrees) that translate the flange by ``offset_mm``.

    The tool keeps pointing the same way; spin about its own axis is free.

    ``offset_mm`` is in the base frame, or in the flange frame if ``tool_frame``.
    ``rotation_deg`` (a base-frame rotation vector, degrees) instead rotates the
    tool about the flange point; the full orientation is then constrained.
    Returns ``None`` if damped least squares does not converge (e.g. at a singularity
    or the edge of the workspace).
    """
    start = forward_kinematics(joints_deg)
    offset_m = np.asarray(offset_mm, dtype=float) / 1000.0
    if tool_frame:
        offset_m = start[:3, :3] @ offset_m
    target_position = start[:3, 3] + offset_m
    target_rotation = start[:3, :3]
    full_orientation = rotation_deg is not None
    if full_orientation:
        rotation_vector = np.radians(np.asarray(rotation_deg, dtype=float))
        angle = np.linalg.norm(rotation_vector)
        if angle > 0:
            target_rotation = _axis_angle(rotation_vector, angle) @ target_rotation

    joints = np.radians(np.asarray(joints_deg, dtype=float))
    identity = np.eye(6)
    for _ in range(iterations):
        error = _pose_error(
            forward_kinematics(np.degrees(joints)),
            target_position,
            target_rotation,
            full_orientation,
        )
        if (
            np.linalg.norm(error[:3]) < position_tolerance_m
            and np.linalg.norm(error[3:]) < rotation_tolerance_rad
        ):
            return list(np.degrees(joints))
        jacobian = _jacobian(joints, target_position, target_rotation, full_orientation)
        step = jacobian.T @ np.linalg.solve(
            jacobian @ jacobian.T + damping**2 * identity, error
        )
        joints = joints + step
    return None
