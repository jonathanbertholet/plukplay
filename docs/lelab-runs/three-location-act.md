# Physical ACT runs with one apple at three locations

The project operator reported on 5 December that the **one-apple, three-location ACT runs had a high success rate without hand guidance**. The runs used the real MechArm270 connected directly to the Mac. The available record of that observation gives no pick-by-pick tally. The software logs provide timing and run outcomes without per-pick labels, so the exact physical success rate remains unquantified.

The run series used [`plukplay/act_1apple_3positions` at revision `ced890d`](https://huggingface.co/plukplay/act_1apple_3positions/tree/ced890d941f99fd84cda17a74dbd604f740915e3), checkpoint **10,000**, with [62 demonstration episodes in the three-position training dataset](https://huggingface.co/datasets/plukplay/set_1apple_3positions/tree/3171dc7c652650822a902a6b7074ff08474fc2e4). The Mac dashboard records the checkpoint and PID for each of the 21 worker logs. The worker starts and terminal events below come from the original files. [Checkpoint identity and Hub evidence](models.md#three-location-checkpoint-evidence) · [Source log excerpts](three-location-act-milestones.jsonl)

## Run chronology

On 4 December 2026, 18 of 21 launches reached the physical control loop. **Nine reached their configured time limit**, seven stopped when joint feedback was lost, and two received a shutdown signal. The other three stopped during robot setup because the power status was off or could not be read. The nine timed sessions include a 300-second session and a 500-second session. A timed session is a worker invocation and may span multiple pick attempts.

Times are Europe/Brussels. The time column is the start of the control loop when recorded and the creation time of the log during setup. Elapsed time ends at the duration-limit event, signal, or start of teardown after a joint-read error. It excludes later return-to-start and cleanup. The end-event line numbers refer to the raw Mac files.

| Local time | Worker log | Configured limit | Elapsed to end event | Observed end event |
| --- | --- | ---: | ---: | --- |
| 12:27:36 | [1796383656940722000.log](inference-events.jsonl#L32) | — | — | Power status unreadable / off · line 28 |
| 12:29:10 | [1796383737538061000.log](inference-events.jsonl#L33) | 60 s | 60 s | Time limit reached · line 203 |
| 12:31:28 | [1796383875349701000.log](inference-events.jsonl#L34) | 300 s | 37 s | Joint feedback lost · line 155 |
| 12:35:24 | [1796384109657577000.log](inference-events.jsonl#L35) | 300 s | 72 s | Shutdown requested · line 408 |
| 12:37:40 | [1796384246352880000.log](inference-events.jsonl#L36) | 200 s | 85 s | Joint feedback lost · line 477 |
| 12:55:42 | [1796385328053932000.log](inference-events.jsonl#L40) | 120 s | 68 s | Joint feedback lost · line 379 |
| 12:58:14 | [1796385480559408000.log](inference-events.jsonl#L41) | 120 s | 105 s | Shutdown requested · line 538 |
| 13:00:33 | [1796385619477944000.log](inference-events.jsonl#L42) | 60 s | 60 s | Time limit reached · line 322 |
| 13:04:20 | [1796385846720349000.log](inference-events.jsonl#L43) | 60 s | 60 s | Time limit reached · line 321 |
| 13:06:50 | [1796385996520857000.log](inference-events.jsonl#L44) | 120 s | 120 s | Time limit reached · line 634 |
| 13:09:41 | [1796386166922405000.log](inference-events.jsonl#L45) | 120 s | 121 s | Time limit reached · line 696 |
| 13:12:51 | [1796386357059228000.log](inference-events.jsonl#L46) | 60 s | 60 s | Time limit reached · line 321 |
| 13:15:51 | [1796386535938094000.log](inference-events.jsonl#L48) | 60 s | 60 s | Time limit reached · line 329 |
| 13:18:05 | [1796386672297120000.log](inference-events.jsonl#L49) | 300 s | 300 s | Time limit reached · line 1646 |
| 13:25:03 | [1796387089455382000.log](inference-events.jsonl#L50) | 946 s | 299 s | Joint feedback lost · line 1657 |
| 13:33:33 | [1796387599823978000.log](inference-events.jsonl#L51) | 500 s | 501 s | Time limit reached · line 2731 |
| 13:43:27 | [1796388193466535000.log](inference-events.jsonl#L52) | 600 s | 22 s | Joint feedback lost · line 140 |
| 13:50:52 | [1796388652911367000.log](inference-events.jsonl#L53) | — | — | Power status unreadable / off · line 28 |
| 13:51:40 | [1796388686754638000.log](inference-events.jsonl#L54) | 600 s | 550 s | Joint feedback lost · line 3083 |
| 14:38:25 | [1796391487597437000.log](inference-events.jsonl#L55) | 600 s | 423 s | Joint feedback lost · line 2328 |
| 14:45:41 | [1796391941424021000.log](inference-events.jsonl#L56) | — | — | Power status unreadable / off · line 28 |


## Video cross-check

The Mac Downloads folder contains an edited 53-second video titled **The Apple Job** (`signal-2026-12-04-12-35-13-411_002.mp4`, SHA-256 `edb241fc86d9c98f532fe1b2c61f49d7d2040228da4ed79748ff98920813533f`). It visibly shows **one physical pick and one deposit**. The apple is on the suction cup during withdrawal around 39–43 s in the export and visible in the red basket around 47–48 s. A hand is visible against the tool during the approach, carry, and release. The clip calls it the first autonomous pick and describes the hand as a visual cue. The edited footage alone cannot establish whether the hand applied guidance, so this deposit stays outside the verified hands-off tally.

The filename suggests 12:35:13 on 4 December, and the Mac saved the file at 12:54:19. The nearest worker log in the three-location series is [`1796384109657577000.log`](inference-events.jsonl#L35), created at 12:35:09, with a policy loop from 12:35:24 to the shutdown signal at 12:36:36. The video lacks an embedded capture timestamp and model or worker identifier. Its onscreen elapsed timer and export timestamps are insufficient to link it to that log.

The recording search covered the LeLab inference cache, project footage, local capture folders, and Downloads. The LeLab preview code publishes the latest camera frame per camera and removes the temporary preview directory after the run. The same-day training recording is documented separately as hand-guided. Photos and unsaved QuickTime recordings were inaccessible. The available footage links **no hands-off pick or deposit to a specific three-location worker**.

## How the evidence fits together

The operator’s report is specific to the three-location ACT checkpoint. The [StartTrial1 video](physical-evidence.md) documents a separate hand-guided collection. The inference cache contains worker logs without corresponding rollout video or a saved deposit count. A joint-read failure can end a timed session after earlier picks, and reaching a time limit only establishes that the worker ran for that interval. None of the session totals is a denominator for physical pick success.
