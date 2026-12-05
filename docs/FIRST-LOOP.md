# First Apple Picking learning loop

Use the supplied **MechArm270 M5 and LeLab** station. The [quick
start](APPLE-PICKING.md) links the physical and software setup; the full
[learning guide](apple-picking/learning.md) covers demonstrations through rollout.

1. Assign the supervisor and controller, count inventory, and record the actual
   station configuration and mentor-approved stopping procedure.
2. Complete the physical setup and USB UART communication. Verify factory
   calibration without rewriting servo zeros as a routine setup step.
3. Use a fixed camera name, view, resolution, start pose, and destination.
4. Have the team record one complete apple pick using the supplied recorder.
   With the pump enabled, the expected state and action contain six joints plus
   the pump command and the configured image stream.
5. Have the team review that episode before collecting more examples. Keep the
   reset separate and identify the task, camera keys, and dataset revision.
6. Train a baseline with the matching environment and selected compute. Record
   the configuration and checkpoint; ACT is the proposed first option.
7. The team runs a supervised policy attempt after confirming the camera
   bindings, seven-value action schema, workspace, and rollout homing option.
8. Record deposit, distractor disturbance, assistance, time, and first failed
   phase. Improve the largest observed problem and repeat consistently.

No fixed number of demonstrations guarantees success. Use the [attempt
record](apple-picking/templates/attempt.md) and preserve the working baseline.
