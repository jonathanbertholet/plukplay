"""Apply the recorded start and standing-camera fit to any existing stage layout."""
import json


def configure_station(station, checkpoint, episode=None):
    profile = json.loads((checkpoint / "recorded-station.json").read_text())
    if episode is None:
        joints = profile["nominal_joints_deg"]
    else:
        joints = profile["episode_joints_deg"][str(episode)]
    station["initial_joints_deg"] = list(joints)
    station["observation_joints_deg"] = list(joints)
    station["camera"].update(profile["twin_camera"])
    station["camera"]["mount_centers_px"] = profile["mount_pixels"]
    station["recorded_start"] = dict(dataset=profile["dataset"], revision=profile["revision"],
                                     frame_index=0, episode=episode, nominal_joints_deg=list(joints))
