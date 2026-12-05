# Digital twin and simulation evidence

The MechArm270 twin combined the course URDF and CAD with six phone photos and standing-camera video. The reconstruction covers the tool, gridded mat, eight fruit mounts, tree face, and three crates. Four fitted phone views gave fruit-center reprojection error of 5.8–13.2 px RMS. Fitting the webcam profile reduced held-out material color error from 26.6 to 9.7 RGB levels per channel. Absolute alignment is a separate measurement. Only 6 of 18 marked nozzle observations met the 10 px geometric criterion. [Standalone twin snapshot](https://github.com/jonathanbertholet/northstar-mecharm-twin/tree/1b292740da0ce98d009a14c47ac7480cf5f380ae) · [Project chronology](../../CHANGELOG.md#mecharm-digital-twin-perception-and-data)

## Dashboards and their sources

| View | Original workspace path | Evidence behind it |
| --- | --- | --- |
| Front-pick experiment | [Dashboard source](../../experiments/front_pick/dashboard.html) | The [dashboard server](../../experiments/front_pick/dashboard.py) serves the HTML, `/api/status`, and replay media. The HTML summarizes the four stages, recorded-start releases, contact conditions, corrective work, training curves, and paired comparisons. It reads the reliability data from `corrective_work.reliability` in `data/front_pick_act/comparison.json`. |
| Stage 4 replay briefing | `dist/northstar-stage-4-replays.html` | Standalone HTML with embedded replays for confirmation attempts 176 and 172 and the successful paired rerun of 243. It includes a comparison of camera and basket placements and modeled joint play. |
| Single-apple data and training | [Data dashboard](../../experiments/single_apple/dashboard.html), [training dashboard](../../experiments/single_apple/training_dashboard.html) | The data view reads `progress.json`. The training view reads `status.json`, `evaluation/summary.json`, and `evaluation/reference_results.json` from its saved run directory. |
| Four-stage attempt records | `data/front_pick_act/evaluation/reliability/attempts.csv` | The original reliability ledger and per-batch summaries. The [compact CSV](reliability-attempts.csv) preserves all 840 rows in this ledger, with batch and attempt IDs, scope, outcome, and original result paths where recovered. |

The [twin](../../simulation/mecharm/README.md) and [experiment code](../../experiments/README.md#code-and-evidence) are in Git alongside the CSV and [confirmation audit](confirmation-audit.json). Full replay media and paths starting with `data/` refer to evidence in the original workspace. The same run can appear in the ledger, dashboard, and release history. Count it once by batch and attempt ID.

## Approaches and outcomes

| Approach | Recorded outcome | Scope |
| --- | --- | --- |
| Scripted geometry baseline | 560/560 distinct fruit-type layouts, 1,120 deposits | Early direct-servo and permissive attachment model, with the station held fixed. The later adapter benchmark passed 28/28 mount pairs, with 56 deposits. The dashboard's scripted history reads the latter batch at `data/mecharm_twin/batches/20261203-203828-396729/summary.json`. |
| ACT real-only and real-plus-twin comparison | Both learned policies completed 0/8 held-out two-apple layouts. The nearest first-apple median was 109.18 mm for real-only and 96.58 mm for mixed. The scripted control completed 8/8 layouts with 16 deposits. | Paired checkpoint comparison at 5,000 training steps. Use `data/front_pick_act/comparison.json` and the linked per-attempt replays. |
| Revised control and stricter suction | ACT moved to absolute waypoints after the relative-action runs repeatedly requested saturated joints. The old proximity model attached across a 3.475 mm air gap, and the loaded-rim model refused attachment in the saved control. | The M6 stall at seed 21 requested beyond four joint limits. Clipping left at most 0.161° from the measured state. The saved air-gap comparison is `data/front_pick_act/demos/rim_orchard/air-gap-control.json`. |
| ACT with camera and basket registration | Stage 4 passed 28/28 at nominal placement, dropped to 20/28 after basket shifts with a fixed route, then returned to 28/28 with registration. | Separate December 3 placement study. These are matched layouts across conditions. [Published placement-tolerance revision](https://huggingface.co/plukplay/scenario-4-sequential-harvest-sim-v1/tree/467d2b7a786a089663c684ca98b67b948c20f782) |
| Four-stage ACT reliability | 777/840 attempts passed. The first wide confirmation was 257/270. The final confirmation was 270/270 with 382 verified simulated deposits, and the paired replay passed 13/13 earlier misses. | December 4 ledger across development, corrections, calibration, and confirmation. The final confirmation and paired replay are included in the 840. [Attempt ledger](reliability-attempts.csv) · [Published Stage 4 reliability revision](https://huggingface.co/plukplay/scenario-4-sequential-harvest-sim-v1/tree/b94d7f1ffd61ff7675473c6b1585177ecf841e0a) |

The final confirmation used nominal positioning and two registered camera/basket shifts, with modeled J1 play of 1° or 1.5°. Its stage counts are subsets of the 270. [Confirmation audit](confirmation-audit.json)

| Stage | What was varied | Passes | Deposits |
| --- | --- | ---: | ---: |
| 1 · Fixed pick | M6, fixed reset, five repeats per station and joint-play combination | 30/30 | 30 |
| 2 · Location | One apple across eight mounts and varied initial joint positions | 64/64 | 64 |
| 3 · Fruit selection | One apple among pears and oranges | 64/64 | 64 |
| 4 · Sequential harvest | Two apples, 28 mount pairs, both pick orders, 112 full arrangements | 112/112 | 224 |

## Follow the failures to the fixes

- **Approach alignment.** Development batch `20261204-004514-250dpxp9`, attempt `006`, failed the M1 straight-in corridor. Attempt `046` stalled for 15 seconds on an M2/M8 layout. The controller revision extended the M1 and M2 approach and changed how the M2 cup loads contact.
- **Second apple at the basket.** Confirmation batch `20261204-005538-qke6611c`, attempts `243` and `252`, lost vacuum before release. The first deposit rolled into the next landing area. The revision changed the affected first-slot release. The resulting M1→M7 replay is attempt `243` in `20261204-011655-0a79qbqp`.
- **Failure totals.** The 63 failed attempts in the reliability ledger comprise 51 stationary timeouts, 10 approach-corridor failures, and two vacuum losses before release. After the revisions, confirmation attempt `176` records a successful tilted M2 pick followed by M6. [Attempt ledger](reliability-attempts.csv)

Deposits were scored using simulated seal, withdrawal, and settled-basket evidence, with separate checks for distractor motion. Two later read-only predictions used saved physical images and encoders. Both recorded zero hardware writes, and pick evidence was unverified. Bare-magnet board registration and the virtual qualification leave loaded contact geometry, valve timing, and physical deposits to be measured at the station. [Physical transfer history](../../CHANGELOG.md#physical-transfer-and-4-december-work)
