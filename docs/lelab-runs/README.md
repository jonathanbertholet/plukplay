# LeLab models and physical run evidence

The Mac LeLab cache preserves **56 inference logs** from 3–4 December 2026 and **13 imported-model job records**. The project’s dashboard logs provide the model source, revision, and checkpoint step for many of those workers. The evidence includes **31 physical control-loop starts** and **one separate encoder-confirmed powered step at M6**. The observed outputs establish setup, motion, and software outcomes at different stages. A scored harvest requires separate evidence of attachment, transport, and deposit. Physical harvest scoring remains unverified in these worker records. The separate StartTrial1 footage shows ten hand-guided deposits. [Physical video evidence](physical-evidence.md)

The operator reported a high hands-off success rate for the one-apple, three-location ACT runs. The dedicated run page pairs that observation with the 21 retained worker logs. [Three-location ACT runs](three-location-act.md)

## Records

| File | Contents |
| --- | --- |
| [Inference index](inference-index.csv) | One row per worker log, including empty logs, with checkpoint, furthest observed activity, and software outcome. |
| [Inference events](inference-events.jsonl) | Original file names, byte counts, SHA-256 digests, and extracted log lines with their original line numbers. Repetitive cadence and feedback warnings include the first example and the full count. |
| [Imported jobs](imported-jobs.jsonl) | The persisted LeLab import records, including model family, Hub repo, state, and training counters. All 13 are import records marked `done` with zero recorded training steps. |
| [Hugging Face models and imports](models.md) | Pinned Hub revisions, training configurations, dataset sources, and the join to Mac imports and worker logs. |
| [Physical pick and deposit evidence](physical-evidence.md) | Timestamped StartTrial1 video and hand-guided outcomes, with the scope of the autonomous Mac logs. |
| [Dashboard events](dashboard-events.jsonl) | Three dashboard-level launch errors and two launch events without a worker PID match. Each unmatched launch shares a timestamp to the second with one empty worker log. |

The default worker and job roots are `~/.cache/huggingface/lerobot/inference_logs/` and `~/.cache/huggingface/lerobot/outputs/train/`. The source dashboard files were in `IMECHackathon2026/.cache/`. In 50 worker records, the Mac worker PID matches a dashboard start. That match recovers the originating checkpoint when a worker’s own log records a temporary checkpoint directory. Four additional worker logs name their local scenario directly. The two empty logs have no content, model identity, or outcome. The index records local time in Europe/Brussels. Timestamps from filenames mark log creation, and timestamps within source lines mark observed events. Extracts omit private machine paths, serial device names, and credentials.

## Checkpoints used by the workers

| Model | Checkpoint | Worker logs | Furthest evidence |
| --- | --- | ---: | --- |
| `plukplay/act_set_clean_20261203` | `d53e521` | 1 | ACT loaded on MPS. MechArm home was commanded, followed by shutdown. |
| Local simulation-trained ACT | Step 2,000 | 1 | ACT loaded on MPS. MechArm home was commanded, followed by shutdown. |
| `plukplay/smolvla_2026-12-03_14-00-38` | `b3c6b55`, step 4,000 | 3 | Two config decode failures and one missing processor dependency. |
| Local Stage 1 simulation release | `scenario-1-m6-sim-v1` | 4 | USB and encoders opened. The startup gate rejected roughly 30 distinct frames/s under the then-current 60 fps requirement. |
| Local Stage 1 StartTrial1 release | `scenario-1-m6-starttrial1-20261204-v1` | 5 | Four target rejections after setup. One bounded M6 step was confirmed by encoder feedback. |
| `plukplay/act_2026-12-04_09-16-49` | `5f1cf8e`, step 10,000 | 13 | Eight physical control loops started. Other attempts stopped during model or robot setup. |
| `plukplay/act_1apple_2positions` | `7db3abe`, step 10,000 | 3 | Three physical control loops started. One received a shutdown signal and two ended in joint-read errors. |
| `plukplay/act_1apple_3positions` | `ced890d`, step 10,000 | 21 | Eighteen physical control loops started, with nine process finishes, seven joint-read errors and two shutdowns. Three attempts failed during robot setup. [Run-by-run breakdown](three-location-act.md) |
| `plukplay/smolvla_2026-12-04_10-03-16` | `6ec60e5`, step 10,000 | 3 | Two physical control loops started and later received shutdown signals. One attempt failed during robot setup. |
| Unresolved | Empty worker files | 2 | Evidence ends at file creation. |

The [job history](imported-jobs.jsonl) also records imports for the four simulation scenario releases and `plukplay/act_2026-12-04_09-45-14`. A checkpoint can exist in the imported-job list without a worker log for that checkpoint. The Stage 1 simulated release and StartTrial1 entries above describe physical launcher attempts using locally staged checkpoints.

## Failure analysis from the logs

- **Checkpoint compatibility.** `1796310277.log:66` and `1796310304.log:66` show SmolVLA config decoding failed on `dtype` and `optimizer_fused`. A later attempt reached model loading before failing on missing `num2words` in `1796310448.log:47`. An early ACT retry hit the same config fields in `1796376487045623000.log:66`. The later SmolVLA checkpoint loaded on MPS and started a physical control loop in `1796384892541319000.log:8–26`. That worker received a shutdown signal at line 974.
- **Camera startup.** The Stage 1 startup check measured 29.96 distinct frames/s and rejected the then-required 60 fps in `1796370630866966000.log:8–19`. The general ACT worker separately rejected an actual 60 fps camera mode while requesting 30 fps in `1796376585129965000.log:43`. Later records show the native-capture path used a negotiated rate near 60 fps while retaining a 30 fps recording configuration. In `1796375260997056000.log:8`, the worker measured 30.20 distinct frames/s.
- **Mount detection and the powered step.** The supervised run `1796377498662544000.log:6–23` records unmeasured vacuum and rim load and aborts when the M6 request detects M3. The bounded-step run `1796375260997056000.log:10–12` reports an M6 target, a sent joint setpoint, and an encoder-confirmed J2 move of **0.62°**. Its last line records that movement. Its cup, fruit, and basket outcomes remain unknown.
- **Runtime cadence and joint feedback.** `1796376857936380000.log:24–26` shows the physical ACT loop starting and reporting a 1.3 Hz iteration against a 30 Hz target, followed by an invalid joint read during the return to the start pose at line 87. The last line reports process completion. A longer three-position ACT worker also reports completion in `1796387599823978000.log:2751`. Its later retry ends in a joint-read exception in `1796388686754638000.log:3083`. Both logs retain their separate outcomes in the index.

## Coverage

The index covers the accessible Mac LeLab worker logs and import records at capture. It records software states independently of task results. Physical control-loop start, commanded home, measured home, encoder-confirmed motion, and process finish each have their own evidence boundary. The team confirmed the robot ran directly through the Mac. The Wendy/Jetson host cache, deleted logs, and separate cloud training logs are outside this capture. Model revisions are exact where the worker or matched dashboard names a snapshot. Local scenario names mark the loaded path without establishing the weights’ Hub revision at that moment.
