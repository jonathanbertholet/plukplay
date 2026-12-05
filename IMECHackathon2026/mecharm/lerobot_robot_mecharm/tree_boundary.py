"""Software motion limit for Northstar's fixed MechArm270 tree station."""

import os
from itertools import product

import numpy as np

from .kinematics import _origin, joint_frames

PROFILE = "northstar-20261203"
PROFILE_ENV = "LELAB_MECHARM_TREE_BOUNDARY"
HOME_BLOCKED_MESSAGE = (
    "The all-zero home pose crosses the tree boundary. Turn off Move to home "
    "before starting and begin from a clear pose."
)

# Fit to the 24 suction-cup positions from clean-set-test_20261203_152304,
# using the URDF pump-head mount and the twin's 79.24 mm cup offset.
# The normal points toward the base. Apply the clearance to the modeled arm
# and tool positions ahead of the magnet faces.
_NORMAL = np.array([-0.87893484, -0.47692740, -0.00371558])
_MAGNET_PLANE_M = -0.163100258
_CLEARANCE_M = 0.0005


class TreeBoundaryViolation(ValueError):
    """An arm pose or command would enter the tree's keep-out half-space."""


def tree_boundary_enabled():
    profile = os.environ.get(PROFILE_ENV, "")
    if profile not in ("", PROFILE):
        raise ValueError(f"{PROFILE_ENV} must be empty or {PROFILE}")
    return profile == PROFILE


def _box_corners(lower_mm, upper_mm):
    return np.array(list(product(*zip(lower_mm, upper_mm, strict=True)))) / 1000


# Link-local bounds, rounded outward to millimetres from the MechArm270 M5
# URDF's visual meshes (with mesh scale, scene transforms and visual origins).
_LINK_CORNERS = tuple(
    _box_corners(lower, upper)
    for lower, upper in (
        ((-46, -43, -30), (45, 48, 62)),
        ((-43, -121, -45), (25, 25, 48)),
        ((-43, -26, -35), (68, 25, 38)),
        ((-35, -22, -51), (30, 20, 21)),
        ((-34, -24, -24), (52, 24, 25)),
        ((-21, -20, -13), (19, 21, 5)),
    )
)
_PUMP_MOUNT = _origin((0, 0, 0.014), (1.5708, 0, -0.785))
_PUMP_CORNERS = np.concatenate((
    _box_corners((-13, -8, -15), (13, 55, 13)),
    _box_corners((-8, 51, -8), (8, 80, 8)),
)) @ _PUMP_MOUNT[:3, :3].T + _PUMP_MOUNT[:3, 3]
_BODY_CORNERS = (*_LINK_CORNERS[:-1], np.concatenate((_LINK_CORNERS[-1], _PUMP_CORNERS)))


def require_tree_clearance(*joint_poses_deg):
    """Reject if any link can enter the keep-out region across these joint ranges.

    The measured pose, previous target and new target define an interval per
    joint. Using the whole interval allows joints to advance at different rates.
    """
    poses = np.asarray(joint_poses_deg, dtype=float)
    if poses.ndim != 2 or poses.shape[1] != 6 or not np.isfinite(poses).all():
        raise TreeBoundaryViolation("Tree boundary requires six finite joint angles")
    lower, upper = poses.min(axis=0), poses.max(axis=0)
    frames = joint_frames((lower + upper) / 2)
    half_width = np.radians((upper - lower) / 2)
    origins = frames[:, :3, 3]
    axes = frames[:, :3, 2]

    # Bound the projection at the interval midpoint using the first derivative
    # and a Taylor remainder. Each link offset is rotated by its upstream joints;
    # its second derivative is bounded by its length times their summed angle
    # changes squared. This covers the space between poses without path sampling.
    angle_span_squared = np.cumsum(half_width) ** 2
    segment_lengths = np.linalg.norm(np.diff(origins, axis=0), axis=1)
    upstream = np.r_[0.0, np.cumsum(segment_lengths * angle_span_squared[:-1])]
    for i, (frame, corners) in enumerate(zip(frames, _BODY_CORNERS, strict=True)):
        points = corners @ frame[:3, :3].T + origins[i]
        slopes = np.cross(axes[:i + 1, None, :], points - origins[:i + 1, None, :]) @ _NORMAL
        linear = np.abs(slopes).T @ half_width[:i + 1]
        remainder = (upstream[i] + np.linalg.norm(corners, axis=1) * angle_span_squared[i]) / 2
        if np.any(points @ _NORMAL - linear - remainder <= _MAGNET_PLANE_M + _CLEARANCE_M):
            part = f"link {i + 1}" if i < 5 else "wrist or suction tool"
            raise TreeBoundaryViolation(f"Tree boundary blocked motion near {part}")
