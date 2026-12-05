# Hugging Face models and LeLab imports

On 5 December 2026, the Plukplay Hub organization exposed **17 model repositories** to the configured account, including 11 private repositories. The Mac LeLab cache contains **13 completed import records**, of which 12 identify Hub repositories and one has no Hub repository field. The recorded imports show zero local training steps. Hub configs describe how models were trained or packaged elsewhere. [Hub organization](https://huggingface.co/plukplay) · [Revision and checkpoint inventory](hugging-face-models.csv) · [Mac import records](imported-jobs.jsonl)

## Direct ACT and SmolVLA

The direct policies use measured joint and pump state plus `standing_cam`. The available direct ACT configs use 100-action chunks and the SmolVLA configs use 50. Logged loop activity is the strongest real-run evidence available for these policies. The model or job status supplies no physical harvest score. [Worker outcomes](inference-index.csv)

| Model at recorded Hub revision | Training config or release | Mac LeLab evidence |
| --- | --- | --- |
| [`act_set_clean_20261203`](https://huggingface.co/plukplay/act_set_clean_20261203/tree/d53e52115a0d40a6d3f9faa6f29046b9b9d9af19) | Set Clean, 10,000 configured updates, root checkpoint | Imported. ACT loaded and issued a home command in one worker log. |
| [`smolvla_2026-12-03_13-00-03`](https://huggingface.co/plukplay/smolvla_2026-12-03_13-00-03/tree/205e50304c1e51eacc3cf5a738d0637791e4b319) | Set Clean, numbered snapshots through 4,000 | Hub checkpoint available. Mac import and worker evidence absent in the indexed capture. |
| [`smolvla_2026-12-03_14-00-38`](https://huggingface.co/plukplay/smolvla_2026-12-03_14-00-38/tree/b3c6b5554e15ff69626b24841ac8522ceb7c104b) | Set Clean, numbered snapshots through 4,000 | Imported. Three step-4,000 startup attempts reached config or dependency errors. |
| [`act_2026-12-04_09-16-49`](https://huggingface.co/plukplay/act_2026-12-04_09-16-49/tree/5f1cf8e7bd7169b68599471e3651f10798993778) | QA19, numbered snapshots through 10,000 | Imported. Eight physical control-loop starts at step 10,000. |
| [`act_2026-12-04_09-45-14`](https://huggingface.co/plukplay/act_2026-12-04_09-45-14/tree/4a6206c200927d0bc02579b8519cd9f3bdeeef58) | QA19, numbered snapshots through 10,000 | Imported. No corresponding Mac worker was identified. The root weight digest differs from the earlier QA19 ACT run. |
| [`smolvla_1apple_1position`](https://huggingface.co/plukplay/smolvla_1apple_1position/tree/6ec60e5476d68c051d553a1c5a8ff0d761abe75d) | QA19, numbered snapshots through 10,000 | The old import name `smolvla_2026-12-04_10-03-16` resolves to this repository at the logged SHA. Two physical control loops started at step 10,000. |
| [`act_1apple_2positions`](https://huggingface.co/plukplay/act_1apple_2positions/tree/7db3abea143527ba0ac3a89d4d7b6a250a9c2c20) | QA41, numbered snapshots through 10,000 | Imported. Three physical control loops started at step 10,000. |
| [`act_1apple_3positions`](https://huggingface.co/plukplay/act_1apple_3positions/tree/ced890d941f99fd84cda17a74dbd604f740915e3) | Three-position dataset, numbered snapshots through 10,000 | Imported. Eighteen physical control loops started at step 10,000. Nine ran to their configured time limit. The operator reported a high hands-off success rate. [Run chronology](three-location-act.md) |
| [`smolvla_1apple_2positions`](https://huggingface.co/plukplay/smolvla_1apple_2positions/tree/3a1bcb947319c3b94488eb4dd1a1107055466fd6) | QA41, 10,000 configured updates. Available numbered weights stop at 9,000. | Mac import and worker evidence absent in the indexed capture. The inspected revision serves weights from numbered checkpoints. |

The logs also identify a local simulation-trained ACT checkpoint at step 2,000. It loaded and issued a home command. It remains a separate local checkpoint in the worker index.

The dataset counts below are from pinned dataset metadata inspected on 5 December. The direct policies’ saved training configs name the dataset repositories and omit the dataset revisions.

| Training dataset | Episodes | Frames |
| --- | ---: | ---: |
| [Set Clean](https://huggingface.co/datasets/jonathanb582/set_clean_20261203_131039/tree/84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5) | 20 | 20,572 |
| [QA19](https://huggingface.co/datasets/plukplay/set1white2_20261204_qa19/tree/36685c61acfbfbfd4dcde8c90e6fbc38589b7397) | 19 | 16,202 |
| [QA41](https://huggingface.co/datasets/plukplay/set1white2_set4_qa41/tree/7497a88323768c614904f01203475dfe3f0e5354) | 41 | 34,791 |
| [Three-position dataset](https://huggingface.co/datasets/plukplay/set_1apple_3positions/tree/3171dc7c652650822a902a6b7074ff08474fc2e4) | 62 | 52,622 |


## Three-location checkpoint evidence

At Hub revision `ced890d941f99fd84cda17a74dbd604f740915e3`, the root weights and the numbered step-10,000 weights have the same Hub-reported SHA-256, `e6dc67c2b61b915cf1920fc3d85c7a6032aba41588c7ef8e4bd5435e1e97930c`. The Mac LeLab logs identify that revision and checkpoint step. The checkpoint uses one standing-camera RGB frame plus seven state values and predicts a chunk of 100 seven-value actions. Its training config names the 62-episode three-location dataset. [Root weights](https://huggingface.co/plukplay/act_1apple_3positions/blob/ced890d941f99fd84cda17a74dbd604f740915e3/model.safetensors) · [Step-10,000 weights](https://huggingface.co/plukplay/act_1apple_3positions/blob/ced890d941f99fd84cda17a74dbd604f740915e3/checkpoints/010000/pretrained_model/model.safetensors) · [Checkpoint config](https://huggingface.co/plukplay/act_1apple_3positions/blob/ced890d941f99fd84cda17a74dbd604f740915e3/checkpoints/010000/pretrained_model/config.json) · [Mac runs](three-location-act.md)

The model card describes ACT and the training recipe. The Hub file tree holds checkpoints, training state, and configuration. It includes no physical evaluation report, per-pick scores, or rollout footage. The hands-off success rate remains unquantified from the Hub and retained Mac logs. [Model card](https://huggingface.co/plukplay/act_1apple_3positions/blob/ced890d941f99fd84cda17a74dbd604f740915e3/README.md) · [Hub file tree](https://huggingface.co/plukplay/act_1apple_3positions/tree/ced890d941f99fd84cda17a74dbd604f740915e3)

## Waypoint ACT releases

The four `sim-v1` releases and the four `starttrial1-20261204-v1` releases all have the **same root model-weight SHA-256**, `b138691c066f1598acdc452a5ed426a174844e90b280c55838195367a727eed0`, according to the Hub file metadata. They package the same weights with scenario-specific runtime and station data. The waypoint model takes an environment-state feature and produces a 19-step plan. The runtime handles camera target selection and physical adapter integration. Each StartTrial1 release links the same pinned physical demonstration dataset for recorded-station data. [Model inventory with exact release revisions](hugging-face-models.csv) · [StartTrial1 recorded-station metadata](https://huggingface.co/plukplay/scenario-1-m6-starttrial1-20261204-v1/blob/55dd74cf232e382db5ae0518a2e0fcd6b5d78ed9/recorded-station.json)

The Mac job history contains all four simulated scenario imports and the Stage 1 StartTrial1 import. The Stage 1 simulation release reached hardware setup in four worker logs and failed its camera cadence gate. The Stage 1 StartTrial1 worker logs include a bounded, encoder-confirmed M6 step and other attempts that stopped during setup or target selection. Local worker logs identify the staged scenario paths. For launches without a recorded snapshot SHA, the CSV keeps the loaded release name and Hub head as separate fields. [Mac worker index](inference-index.csv) · [Physical evidence](physical-evidence.md) · [Simulated qualification](../digital-twin/README.md)

The published Stage 4 simulation release reports **112/112 confirmation runs with 224 simulated deposits**. This is the Stage 4 subset of the four-stage confirmation campaign. [Stage 4 model card](https://huggingface.co/plukplay/scenario-4-sequential-harvest-sim-v1/blob/b94d7f1ffd61ff7675473c6b1585177ecf841e0a/README.md)
