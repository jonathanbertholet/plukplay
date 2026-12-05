"""Use measured station geometry to register images and ACT's delivery waypoints."""

from functools import partial

import cv2
import mujoco
import numpy as np

from policy import ROOT

import sys
sys.path.insert(0, str(ROOT/"simulation/mecharm"))
from mecharm_twin.model import camera_axes, load_station
from mecharm_twin.suction_ik import SuctionIK


CAMERA_HEIGHT_MM = {"A": 3, "B": -3}


def shift_camera_height(station, profile):
    offset = CAMERA_HEIGHT_MM[profile]
    for key in ("position_m", "look_at_m"):
        station["camera"][key][2] += offset / 1000
    return offset


def project_points(points, camera):
    x_axis, y_axis = camera_axes(camera["position_m"], camera["look_at_m"], camera["up_world"]).reshape(2, 3)
    relative = points - camera["position_m"]
    depth = relative @ -np.cross(x_axis, y_axis)
    fx, fy, cx, cy = camera["intrinsics_fx_fy_cx_cy"]
    return np.column_stack((cx + fx*(relative @ x_axis)/depth, cy - fy*(relative @ y_axis)/depth))


def register_camera(reference, camera):
    points = np.array([fruit["position_m"] for fruit in reference["fruits"]])
    normal = np.array(reference["tree"]["axes_xy"][3:])
    normal /= np.linalg.norm(normal)
    # Use the plane through the nominal mount centers at apple depth.
    plane = points - ((points - points.mean(axis=0)) @ normal)[:, None]*normal
    transform, _ = cv2.findHomography(project_points(plane, camera), project_points(plane, reference["camera"]))
    if transform is None:
        raise ValueError("Could not register the calibrated standing camera")
    return partial(cv2.warpPerspective, M=transform, dsize=(camera["width"], camera["height"]))


def translate_basket_waypoints(kinematics, offset, plan, release_stage):
    corrected = plan.copy()
    twin = kinematics.t
    data = kinematics.kin
    # Shift the carry point above the crate, the lowering and release, and the
    # withdrawal and settling pose. Return to the original observation pose.
    for index in range(release_stage-4, release_stage+3):
        joint_goal = np.radians(plan[index, :6]*90 + twin.offsets)
        data.qpos[twin.qadr] = joint_goal
        mujoco.mj_kinematics(twin.model, data)
        point = data.site_xpos[twin.tip_id].copy() + offset
        axis = data.site_xmat[twin.tip_id].reshape(3, 3) @ kinematics.axis_local
        solved = kinematics.ik(point, axis, joint_goal)
        corrected[index, :6] = (np.degrees(solved)-twin.offsets)/90
    return corrected


def register_station(twin):
    """Receive calibration from the station setup, independent of fruit observations."""
    reference = load_station()
    transform_image = register_camera(reference, twin.config["camera"])
    nominal_basket = next(b for b in reference["baskets"] if b["name"] == twin.target_basket["name"])
    shift = np.subtract(twin.target_basket["position_m"], nominal_basket["position_m"])
    if twin.config.get("recorded_start") and not np.any(shift):
        return transform_image, None
    kinematics = SuctionIK(twin, np.random.default_rng(0))
    return transform_image, partial(translate_basket_waypoints, kinematics, shift)
