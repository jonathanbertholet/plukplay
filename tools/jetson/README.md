# Jetson deployment preparation

For the current Apple Picking track, use the [Apple Picking setup](../../docs/apple-picking/quick-start.md). The Station and ElRobot steps below apply to the earlier Embodied preparation.

## Intended layout

- **Mac:** MuJoCo, the rehearsal pilot, and the simulator-only MCP connection.
- **Jetson:** NormaCore Station beside the arms/cameras, plus the event's tested
  policy-inference environment and checkpoint.
- **Provided Hugging Face GPU:** model training; transfer the resulting checkpoint
  to the Jetson for inference.

The local simulator MCP has no physical-robot backend. A Jetson/Station connection
is a separate step, with explicit host details and the event's calibrated setup.

## Open-source components

- [NormaCore](https://github.com/norma-core/norma-core): Station, drivers, teleop,
  ElRobot geometry, custom dataset export and SmolVLA example. Already downloaded
  on the Mac at `v0.1.0-beta.11`; use the event-tested release on the board.
- [LeRobot](https://github.com/huggingface/lerobot): learning and dataset tools;
  installed on the Mac. Use the event's ElRobot adapter and correct format.
- [MuJoCo](https://github.com/google-deepmind/mujoco): the Mac simulator.
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk): the local
  simulator tool interface.

The Jetson additionally needs NVIDIA JetPack and GPU libraries. Select those for
the actual board. Install a PyTorch build compatible with its JetPack/CUDA and
system Python; copying the Mac virtual environment or blindly syncing the Mac's
training lock is not a Jetson deployment strategy.

## First board step

No board model, JetPack version or SSH host has been supplied yet. Once available:

```bash
./tools/jetson/inspect-jetson USER@JETSON_HOST
```

This uses your existing SSH access and prints only board/OS/JetPack/Python/CUDA
metadata. It does not install software or access cameras, motors or calibration.
Inspect the result, then choose the event-supported Station ARM64 artifact and
GPU-compatible inference environment. Do not reflash a supplied board without the
organizer's instructions.

Record the host, Station ports, bus IDs, frozen calibration, joint ordering,
camera mapping, checkpoint path and supported stop procedure in
`config/event.local.json`. Prefer SSH tunnels for Mac access to services bound to
the board's loopback interface; do not expose an unauthenticated control service
on the venue network.

The upstream SmolVLA example assumes 6-dimensional SO-101 observations/actions.
ElRobot is 7+1 DoF. The event-tested adapter/schema must resolve that before any
policy is used with the real follower.

References:
[PyTorch on Jetson](https://docs.nvidia.com/deeplearning/frameworks/install-pytorch-jetson-platform/),
[NVIDIA compatibility matrix](https://docs.nvidia.com/deeplearning/frameworks/install-pytorch-jetson-platform-release-notes/pytorch-jetson-rel.html).
