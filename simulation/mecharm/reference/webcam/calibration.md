# Standing camera calibration

The `recorded_webcam` profile matches the appearance of the decoded 640×480 RGB policy input from the apple-picking station. It includes the combined effects of the scene materials, lighting, camera and recording pipeline. A different station or renderer may need a new fit.

The original frame comparison used episode 10 at frame zero. The [source frame records](frames.json) and pinned dataset give the locations of the original media.

## Capture and fit

The source was the unaugmented `observation.images.standing_cam` video from [set_clean_20261203_131039 at revision 84fb01f](https://huggingface.co/datasets/jonathanb582/set_clean_20261203_131039/tree/84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5). Each synthetic view used the recorded six joint angles at frame zero, the reference camera, the visible tool tag and the default mounted fruit. Fruit types occupied different mounts across recordings. The real footage also contains people, a workroom, moving shadows and changes in focus.

| Sampling | Episodes |
|---|---|
| Color fit | 0, 3, 4, 7, 9, 12, 16 |
| Held-out color comparison | 1, 5, 8, 10, 19 |

Visible fruit were grouped by species. For each species, 19×19-pixel interior patches contributed median RGB and samples near the 15th and 85th brightness percentiles. Additional swatches sampled the green canopy, brown trunk, yellow border, mounting tape, blue stand, light enclosure and three crates. Separate sample locations in each image accounted for the registration error. Sections containing an occluder were omitted from the fruit samples. The color targets use the median across fitting episodes so a large patch or a single exposure has limited influence.

The first candidate raised exposure by 0.2 stops. A second candidate fitted the median colors. Adding the darker and brighter fruit samples improved fruit shading in leave-one-episode-out comparisons on the fitting set. The final implementation interpolates the measured color offsets into a 33³ RGB lookup table. It preserves full-resolution luma and downsamples and reconstructs chroma to approximate the source H.264 4:2:0 footage.

## Held-out results

Errors below are mean absolute differences in 8-bit RGB levels per channel. Each episode and material contributes one median where visible. The fruit shading metric also samples the darker and brighter portions of each species. Both metrics use the same material regions for all three candidates.

| Profile | Material color error (57 medians) | Fruit shading error (42 samples) |
|---|---:|---:|
| Raw render | 26.6 | 26.6 |
| Exposure +0.2 stops | 21.3 | 24.3 |
| Recorded webcam | **9.7** | **9.5** |

Horizontal scanlines across visible fruit silhouettes gave a median 10–90% edge width of 2.8 pixels in the held-out footage, 3.3 in the raw twin and 3.0 with the profile. Additional whole-frame blur widened the simulated edges. In 24-frame windows at 25%, 55% and 80% of the twelve episodes, 1,745 flat-patch comparisons survived the duplicate-frame, motion and texture screens. The median estimated temporal luma noise was 0 levels, and the 75th percentile was 1.17 levels. This estimate uses adjacent decoded frames after subtracting their mean shift and dividing the difference standard deviation by √2. Video compression and repeated local pixels contribute to the low values. The profile therefore uses deterministic color processing without independent frame grain.

The comparison measures appearance of visible station materials in one recording setup. Camera pose, fruit placement, specular reflections, room background, autofocus changes and capture latency remain sources of discrepancy.
