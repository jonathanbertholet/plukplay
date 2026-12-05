# Perception and SAM

| Experiment | Code | Data and evidence |
| --- | --- | --- |
| Review SAM 2.1 masks of the board, tool, and people | [Download the pinned SAM weights](download_sam.py), [prompt and review masks](review_masks.py), [review page](sample_review.html) | [Original standing-camera dataset](https://huggingface.co/datasets/jonathanb582/set_clean_20261203_131039/tree/84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5) · [Weights revision](evidence/sam2-weights.json) · [Sample run log](evidence/sam2-mask-review.log) |
| Keep visible task objects and reject hand occlusion | [Object-only sample builder](clean_object_samples.py), [sample viewer](object_sample_review.html) | [Object-only run log](evidence/sam2-object-only-review.log) · [Six-frame review decisions](evidence/sam2-sample-review.json) |
| Replace the background with deterministic plates | [Job setup and source download](setup_job.py), [mask, encode and align frames](augment_backgrounds.py), [dashboard](dashboard.html), [historical uploader](upload_dataset.py) | [Source revision](evidence/source-revision.json) · [Quality rejection](evidence/background-rejected.json) |
| Detect apples by RGB and map them to mounts | [Board-constrained detector](../../simulation/mecharm/mecharm_twin/apple_detection.py), [twin camera model](../../simulation/mecharm/mecharm_twin/camera.py) | [Magnet calibration holds](../../station/patches/tree-boundary/magnet-contact-poses.csv) · [Calibration measurements](../../simulation/mecharm/reference/webcam/calibration.md) · [Scripted pick results](../scripted/README.md) |

SAM 3 was considered for surface targeting. SAM 2.1 was run on annotated sample frames, using boxes and positive and negative points. The object-only review rejected samples in which a hand hid necessary geometry. The separate background-replacement job used conservative color and region masks and retained the original state, action and pump timings. Its 20 augmented episodes were paired with their 20 originals. Floating face fragments and hard mask boundaries caused the candidate to be rejected before publication and training.

## Reproduce the sample review

From the repository root, use the [station Python environment](../../station/README.md#installation) for the video and model tools. The scripts use `data/background_augmentation_20261203/` for input, weights, previews and output. Restore the source at the revision above or use `setup_job.py` to resolve and save a source revision for a new job.

```sh
python3 experiments/perception/setup_job.py
station/.venv/bin/python experiments/perception/download_sam.py
station/.venv/bin/python experiments/perception/review_masks.py
station/.venv/bin/python experiments/perception/clean_object_samples.py
```

The sample outputs go to `review_v2/` and `review_v3/`. The logs in `evidence/` retain experiment messages and omit host-specific library diagnostics. Full recordings and preview images remain with their source dataset and original job directory.
