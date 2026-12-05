"""Stage 4 action decoding at the boundary of the MechArm policy driver."""
import math


def compensate_joint1(target, measured, half_width):
    """Take up calibrated play in the direction of travel before the normal write limiter."""
    error = target - measured
    return target + half_width * max(-1., min(1., error / .2))


def waypoint_action(row):
    if len(row) != 7 or not all(math.isfinite(value) for value in row):
        raise ValueError("A decoded waypoint sample needs six finite joint degrees and one pump level")
    return {**{f"joint{i + 1}.pos": float(row[i]) for i in range(6)}, "pump.pos": float(row[6])}
