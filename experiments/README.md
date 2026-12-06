# Experiments

We tried several ways to get the MechArm270 to pick apples and leave the other fruit alone. The experiments cover perception, mapping a camera target to a robot pose, collecting demonstrations, and learning how to move and when to release suction. Results below retain their original scope, including the contact model and success criteria used in each simulation and the control mode seen on the real station.

[Perception and SAM](#perception-and-sam) · [Magnet coordinates and scripted control](#magnet-coordinates-and-scripted-control) · [Digital twin and training data](#digital-twin-and-training-data) · [Learned policies](#learned-policies) · [Reliability and physical transfer](#reliability-and-physical-transfer)


## Code and evidence

| Approach | Start here |
| --- | --- |
| SAM masks, background replacement, RGB detection | [Perception source, datasets and review logs](perception/README.md) |
| Magnet coordinates, tree registration, scripted simulation | [Scripted controller, twin source and batch results](scripted/README.md) |
| Real and synthetic single-pick data, direct ACT and SmolVLA | [Collection, packaging, evaluation and physical-run evidence](single_apple/README.md) |
| Real-only and mixed ACT, corrective demos, waypoint ACT and qualification | [Training and evaluation code, simulation results and reliability ledger](front_pick/README.md) |

The experiment pages link exact dataset revisions and checked-in evidence. The [project chat index](../docs/project-chats.md) traces the discussions that informed those approaches. The code continues to read restored datasets, weights, and raw media from the original `data/` layout. The [source inventory](../docs/source-inventory.md) records dependency and artifact locations.

## Perception and SAM

| Approach | What we tried and what happened |
| --- | --- |
| **SAM 3 for apple localization** | Considered using Segment Anything to identify individual toy apples and return visible surface targets. The project moved forward with an RGB baseline for the printed board. SAM 3 stayed at the design stage. [Perception timeline](../CHANGELOG.md#3-december--visual-augmentation-and-recorded-webcam-profile) |
| **SAM 2.1 masks for removing people** | Ran prompted SAM 2.1 tiny offline on six difficult sample frames. Used boxes, positive and negative points, overlays, and composites to review whether we could retain the tree, fruit, tool and hose while removing people. Hand occlusion sometimes hid the actual fruit or tool, so those frames were flagged or excluded. The SAM workflow stayed at sample review. [Mask experiment history](../CHANGELOG.md#3-december--visual-augmentation-and-recorded-webcam-profile) |
| **Rule-based background replacement** | Prepared a separate LeRobot dataset with 20 original episodes and 20 background variants. The replacement mask protected task regions and preserved synchronized video, joint, and pump timestamps. Review found floating face fragments, hard boundaries, and damaged tool edges. The candidate was rejected before upload and training. [Augmentation decision](../CHANGELOG.md#3-december--visual-augmentation-and-recorded-webcam-profile) |
| **RGB detection and mount assignment** | Searched the standing-camera image for red fruit inside the green board region, estimated each apple center, and assigned it to a numbered mount. The scripted controller used the result to pick a target and rescanned after deposit. The waypoint controller also classified the two apple orientations from appearance. [Detector](../simulation/mecharm/mecharm_twin/apple_detection.py) · [Target-selection history](../CHANGELOG.md#3-december--magnet-coordinate-targeting-and-apple-selection) |

## Magnet coordinates and scripted control

**Magnet-coordinate approach.** We recorded three passes over the eight bare magnets and extracted 24 stable holds. Each hold paired six measured joint angles with a mount ID and reference-image pixels. The camera identifies the occupied mount. The registered board and tool geometry supply the approach reference. Bare-magnet poses provided repeatable landmarks, and a loaded apple needed its own contact offset. The magnet data also supported a tree-plane guard for moments when the wrist blocks the camera. [Magnet workflow](../docs/apple-picking/magnet-guided-pipeline.md) · [24 recorded poses](../station/patches/tree-boundary/magnet-contact-poses.csv) · [Guard documentation](../station/patches/tree-boundary/README.md)

**Scripted geometry teacher.** We used the assigned mount, inverse kinematics, a front approach and withdrawal, and separate landing slots in the red basket. The early direct-servo simulation passed **560/560 fruit layouts**, with **1,120 deposits** under its permissive suction model and fixed station placement. A later sweep with the physical-style command adapter passed **28/28 mount pairs**, with 56 deposits and zero wrong-fruit picks under the scoring rules then in use. These runs supplied training demonstrations and a reference for learned policies. [Scripted harvest source](../simulation/mecharm/harvest.py) · [Simulation results](../docs/digital-twin/README.md#approaches-and-outcomes)

## Digital twin and training data

| Approach | What we tried and what happened |
| --- | --- |
| **ElRobot rehearsal** | Before the Apple Picking pivot, we practiced pick-and-place waypoint planning and collision previews with NormaCore and built a native MuJoCo ElRobot scene. The rehearsal ran with hardware drivers disabled. [Pilot](../tools/pilot/README.md) · [ElRobot simulation](../simulation/README.md) |
| **MechArm digital twin from photos and video** | Reconstructed the arm, nozzle, printed tree, eight detachable mounts, fruit and crates from robot geometry, six phone photos, and standing-camera video. Four fitted views gave **5.8–13.2 px RMS** fruit-center reprojection error. The twin let us replay runs and vary start pose, layout, fruit appearance, camera, lighting and selected dynamics. [Reconstruction and fidelity](../docs/digital-twin/README.md) · [Photo fit data](../simulation/mecharm/reference/photo_fit.json) |
| **Real-to-sim camera calibration** | Fitted the simulated webcam profile on seven real episodes. On five held-out episodes, mean material color error fell from **26.6 to 9.7 RGB levels per channel**. Geometric alignment was harder. Six of 18 marked nozzle observations met the 10 px criterion. [Camera and geometry evidence](../docs/digital-twin/README.md) · [Webcam filter source](../simulation/mecharm/mecharm_twin/camera.py) |
| **Physical demonstrations** | Reviewed 20 original recordings, then curated 24 single-apple clips. Recovered approach frames and synchronized them with joint and pump readings. Six physical test clips stayed separate. A later StartTrial1 recording shows ten hand-guided physical deposits and supplied recorded station poses. [Dataset lineage](../CHANGELOG.md#3-december--real-demonstrations-review-tools-and-dataset-publications) · [StartTrial1 video evidence](../docs/lelab-runs/physical-evidence.md) |
| **Synthetic scale-up and action alignment** | Published 1,000 successful simulator demonstrations. The early dataset used next-frame measured positions as action labels. Later teacher exports logged targets actually accepted by the bounded command adapter, along with camera frames, measured joints and task phases. This matched the training action format more closely to execution. [Simulation-only dataset](https://huggingface.co/datasets/jonathanb582/mecharm270_apple_pick_one_synthetic_v1) · [Training comparisons](../CHANGELOG.md#3-december--front-pick-act-control-saturation-and-corrective-demonstrations) |

We used Re³Sim, MimicGen, RialTo and RoboCasa365 as references for sim-to-real design. The comparison highlighted two immediate problems in our own system: the early twin's direct servos differed from the physical command adapter, and achieved joint positions differed from requested targets. [Sim-to-real strategy notes](../CHANGELOG.md#3-december--baselines-and-simulator-to-real-strategy)

## Learned policies

### Direct ACT and SmolVLA

The direct policies take standing-camera RGB and measured joint and pump state. The archived ACT configs predict chunks of 100 actions. The available SmolVLA configs predict chunks of 50. The [Hub model inventory](../docs/lelab-runs/models.md) connects training datasets, checkpoint revisions, LeLab imports and worker logs.

- **ACT on physical demonstrations.** The original Set Clean model moved and activated suction in its early twin replay, with zero fruit collected. Later direct ACT checkpoints used one-, two-, and three-position training data and ran on the real arm. The operator reported a high hands-off success rate for the three-location ACT checkpoint. Its Mac logs capture 21 launches and 18 physical control-loop starts. The per-pick success rate remains unquantified. [Early baseline](../CHANGELOG.md#3-december--baselines-and-simulator-to-real-strategy) · [Three-location run chronology](../docs/lelab-runs/three-location-act.md)
- **SmolVLA vision-language-action policy.** Early Mac retries exposed config compatibility errors and a missing processor dependency. A later one-position checkpoint reached two physical control loops. A scored physical deposit rate remains unavailable for those runs. [Checkpoint and log evidence](../docs/lelab-runs/models.md#direct-act-and-smolvla)

### Synthetic fine-tuning, mixed ACT, and corrective data

| Approach | What we tried and what happened |
| --- | --- |
| **Simulation-only fine-tuning** | Fine-tuned the early ACT from the 1,000-pick synthetic dataset. At 1,000 and 2,000 updates it produced **0/8 deposits** in each paired simulation sweep, while logged training-action replay succeeded **8/8**. At 5,000 updates it deposited **2/16** apples over two sweeps and once grasped a pear. Replaying a successful action trace was easier than learning to recover from the policy's own errors. [Fine-tuning results](../CHANGELOG.md#3-december--baselines-and-simulator-to-real-strategy) |
| **Real-only versus real-plus-twin ACT** | Started both policies from the same real ACT checkpoint and trained with bounded action targets. On eight held-out two-apple layouts, each learned policy deposited **0/16**, while the scripted teacher deposited **16/16**. Mixed data reduced median nearest approach from **109.2 mm to 96.6 mm**, with no deposit improvement in that comparison. [Matched ACT comparison](../docs/digital-twin/README.md#approaches-and-outcomes) · [Policy source](front_pick/policy.py) |
| **Corrective demonstrations and absolute waypoints** | Investigated an M6 stall where the learned relative actions repeatedly exceeded four joint limits. Captured scripted recoveries from states reached by ACT, then trained absolute joint waypoints gated by measured encoder position. The revised approach passed five held-out M6 starts in simulation. A short-lived rule for pump-off over the basket passed 8/8 single-pick layouts. The later four-stage policy used learned pump commands. [Corrective experiment history](../CHANGELOG.md#3-december--front-pick-act-control-saturation-and-corrective-demonstrations) · [Waypoint ACT source](front_pick/waypoint_act.py) |

## Reliability and physical transfer

- **Strict suction and deposit scoring.** A negative control showed the early proximity latch could grasp across a **3.475 mm air gap**. The stricter model required sustained load on separated cup-rim segments and refused that control. Qualification also scored the front approach, distractor movement and whether the apple settled in the basket. [Contact experiment](../CHANGELOG.md#3-december--orchard-policies-and-the-stricter-suction-simulation) · [Contact implementation](../simulation/mecharm/mecharm_twin/environment.py)
- **Placement and device conditions.** Moving the basket reduced the unregistered Stage 4 controller to **20/28** in simulation. Registering the camera and delivery waypoints restored **28/28** on the matched layouts. Later runs modeled joint play and used LeLab’s decoder and command path with simulated serial and sensors. The physical board fit reduced residual on the measured bare-magnet points from **82.7 mm to 5.2 mm RMS**. Two read-only predictions used recorded physical observations and carried out zero hardware writes. [Placement study](../CHANGELOG.md#3-december--camera-and-basket-placement-tolerance) · [Physical registration](../CHANGELOG.md#34-december--board-registration-and-camera-identity) · [Device-condition record](../docs/apple-picking/act-handoff.md#device-condition-verification--december-4)
- **Four-stage confirmation.** The final simulated suite passed **30/30** fixed-M6 runs, **64/64** single-apple location runs, **64/64** apple-selection runs with distractors, and **112/112** sequential two-apple runs. That gave **270/270** and **382 simulated deposits**. The broader ledger contains **840 attempts and 63 failures**, including development and calibration. [Confirmation and failure analysis](../docs/digital-twin/README.md) · [Attempt ledger](../docs/digital-twin/reliability-attempts.csv)

The [physical run records](../docs/lelab-runs/README.md) distinguish hand-guided video deposits, observed policy activity and operator-reported hands-off performance. The [source inventory](../docs/source-inventory.md) identifies source and artifacts that still live in the original workspace.
