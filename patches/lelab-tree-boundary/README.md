# Northstar LeLab tree boundary

This patch adds the MechArm270 motion guard for the Northstar apple-picking station. It is based on the [IMECHackathon2026 LeLab bundle at `9f1ea82`](https://github.com/ArnavG07/IMECHackathon2026/tree/9f1ea824a9f17a9dd7af124c19d3fc14053f2c72).

## Install

For an unpatched station bundle at `IMECHackathon2026/`, run this from the Northstar repository root:

```sh
git apply --directory=IMECHackathon2026 patches/lelab-tree-boundary/northstar-tree-boundary.patch
```

For a separate checkout of the LeLab bundle, run `git apply /absolute/path/to/northstar-tree-boundary.patch` from that checkout's root. The Northstar station copy that already contains `mecharm/lerobot_robot_mecharm/tree_boundary.py` has the guard installed.

## Start the guarded station

Use the same arm calibration, suction tool, and tree pose as the recording. From the LeLab bundle directory:

```sh
LELAB_MECHARM_TREE_BOUNDARY=northstar-20261203 ./launch.sh --no-open
```

For policy rollouts, start from a clear pose and disable **Move to the home pose (all joints 0°) before starting**. The all-zero pose puts the cup about 67 mm beyond the fitted magnet plane.

## Calibration and limits

The [24 recorded magnet holds](magnet-contact-poses.csv) supply six measured joint angles per pose. Forward kinematics with a 93.24 mm flange-to-cup offset gives the contact points in the arm-base frame. The fitted normal toward the arm base is `(-0.87893484, -0.47692740, -0.00371558)`, and its dot product with a point on the fitted plane is `-0.163100258 m`. The plane fit has 0.9 mm RMS and 2.2 mm maximum residual.

LeLab checks the modeled arm and cup across the joint ranges between measurement, prior target, and proposed target before sending powered motion. The guard keeps them 15 mm in front of the magnet plane. That clearance allowance is provisional pending hardware measurement of tracking and stopping distances. If the tree moves relative to the arm, re-register it before using the profile again. Contact through an attached fruit can still load the tree.
