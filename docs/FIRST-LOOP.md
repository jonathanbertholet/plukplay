# First working loop

Proceed with the event's hardware instructions and supervision.

1. Identify the leader, follower, correct supplies and mounting. Ask how to stop
   the system and how torque release affects this arm. Record the bus IDs.
2. Use the event-approved calibration, freeze/save it as instructed, and record
   its version. Confirm the joint and gripper order, units and camera mapping.
3. Establish teleoperation for a small, unobstructed motion. The upstream Python
   teleop example disables follower torque on exit: support it before stopping.
4. Record a short, clean demonstration. Fix the camera position and a repeatable
   starting state. Note the recording's start/end tags or episode identifiers.
5. Export that small recording. Inspect the video, joint/action dimensions,
   image keys, task text and episode boundaries before collecting a large batch.
6. Confirm which reader/converter and GPU training command match the export.
   Keep the first GPU job short; save its configuration and checkpoint.
7. With the event's operating procedure, try one limited behaviour and log
   success, failure and human assistance. For IK, solve first without execution.
8. Improve the largest observed failure, then repeat under the same conditions.

No fixed number of demonstrations guarantees success. Prefer consistent, usable
examples and inspect them before investing more recording or GPU time.
