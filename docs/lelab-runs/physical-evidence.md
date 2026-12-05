# Physical picks and deposits on the Mac station

The MechArm270 visibly carried a toy apple and released it into the red basket in **all 10 hand-guided episodes** of the saved StartTrial1 recording. An operator’s hand is visible guiding the arm. This establishes that the real tool and basket setup could carry and deposit the fruit under human guidance. The autonomous ACT and SmolVLA worker logs establish policy activity and some movement. The operator reported successful hands-off picking in the three-location ACT series. The retained logs give no scored physical deposit tally for that series. [Three-location ACT runs](three-location-act.md)

## Standing-camera evidence

| What | Source |
| --- | --- |
| Recording | [StartTrial1 dataset at `a9bbf8d`](https://huggingface.co/datasets/jonathanb582/starttrial1_20261204_091602/tree/a9bbf8dde45f466c0175ab37f563a53bcf37c537), 10 episodes, 7,061 frames, 30 fps. |
| Original video | [Standing camera, chunk 000, file 000](https://huggingface.co/datasets/jonathanb582/starttrial1_20261204_091602/blob/a9bbf8dde45f466c0175ab37f563a53bcf37c537/videos/observation.images.standing_cam/chunk-000/file-000.mp4), 640 × 480. Verified local copy SHA-256 `5157fb2fd9530306d3dc0ee94b9ad2625e8c2a85faa3659f82d0aef8c6e7f219`. |
| Frame references | [Episode and video timestamps](starttrial1-physical-deposits.csv) · [Cropped release frames for all ten episodes](starttrial1-basket-frames.jpg) |

The visual check used the frames around the pump-off transition in each episode. The apple is visible on the cup before release, and inside the red basket after release. Episode 0 already has fruit in the basket before the reviewed release. Episode 6 ends one frame after the logged transition. In some other episodes a person retrieves the apple shortly afterward. These clips establish deposits visible on camera. A uniform settling duration and a physical suction-force measurement remain unverified.

Episode 7 gives the clearest link to the project’s pose calibration. The [station preset](../../station/configs/starttrial1-m6.json) identifies the source mount as M3. The apple is visible on the cup as the operator withdraws from the tree around episode frame 540 (179.333 s in the video file). At frame 660 (183.333 s) the apple is still attached during transport. At frame 721 (185.367 s) it is above the red basket. At frame 723 (185.433 s), the logged pump-state channel changes to off and the apple is visible in the basket. At frame 738 (185.933 s), the cup has withdrawn and the apple remains visible in the basket. The preset later transfers the recorded M3 geometry to an estimated M6 pose.

## Autonomous runs and host coverage

The team confirmed the robot ran through a direct Mac-to-MechArm connection. The Mac inference cache contained **56 worker logs and zero saved video or still-image files**. The logs show **31 physical policy control-loop starts** and a separately recorded encoder-confirmed M6 step. Record completion, cooldown, and a pump command describe software or actuator events. The saved episode footage above shows human-guided demonstrations. A continuous policy-run video or independent linked attachment and deposit feedback would be needed to score an autonomous harvest. [Mac worker index](inference-index.csv) · [Worker events](inference-events.jsonl)

Wendy reported the enrolled Jetson offline during the 5 December check. The three locally retained Wendy deployment bundles were application and dashboard packages with no video or run logs. The direct Mac connection is the confirmed path for the physical runs under review.
