# Plukplay source inventory

Updated 5 December 2026 for the first station import. Plukplay is the source archive for the Apple Picking project and its earlier ElRobot rehearsal. This inventory records what the archive already contains, the upstream ancestry, and which local components still await consolidation. Browse the [project archive](archive/README.md) by topic or the [changelog](../RELEASE_NOTES.md) by date.

## Source snapshots

| Source | Revision | What it contains |
| --- | --- | --- |
| [Plukplay `main`](https://github.com/jonathanbertholet/plukplay/tree/f4f1111339b602d874f402d375a85548d67a9638) | `f4f1111` | Private repository. Five commits cover the team workspace, ElRobot rehearsal and simulator, operator console, and Jetson preparation. Formerly `embodied-north-star-2026`. |
| Archive station import | [Organizer baseline `c492803`](https://github.com/jonathanbertholet/plukplay/commit/c492803f80c24ac8c47e8b9c094563ea4697475a) | The archive starts from the original draft PR commit and incorporates the supplied station history before recording the local customization. |
| [Organizer station](https://github.com/ArnavG07/IMECHackathon2026/tree/9f1ea824a9f17a9dd7af124c19d3fc14053f2c72) | `9f1ea824a9f17a9dd7af124c19d3fc14053f2c72` | Exact pinned Git revision imported into the archive under `IMECHackathon2026/`. |
| Local working tree | Based on `f4f1111` | Source of the archived custom station overlay and the remaining twin, data tooling, evaluation, and plugin work awaiting import. |
| [Draft PR #1](https://github.com/jonathanbertholet/plukplay/pull/1) | `ccb8bb6` on `codex/lelab-tree-boundary` | Three files for the distributable LeLab tree-boundary patch, based on `main` at `f4f1111`. |
| [Standalone twin `main`](https://github.com/jonathanbertholet/northstar-mecharm-twin/tree/1b292740da0ce98d009a14c47ac7480cf5f380ae) | `1b29274` | Public, self-contained twin snapshot with setup for macOS arm64, Linux x86-64, and Windows x64. |

## Local source map

| Component | Paths and entry points | Archive status |
| --- | --- | --- |
| ElRobot rehearsal and simulator | [`pilot/`](../pilot/), [`simulation/`](../simulation/README.md), root pilot and MuJoCo launchers | Tracked historical workflow with its own environment lock. The ElRobot MCP entry point is in `simulation/mcp_server.py`. |
| Operator console and deployment | [`foundation/`](../foundation/), [`deploy/`](../deploy/README.md), [`mcp.json`](../mcp.json) | Tracked console, attempt logging, dataset inspection, operator MCP, SSH/Jetson helpers, and feedback bridge. Generaloid remains a pinned dependency at `65f9cf0`, restored by `foundation/setup-generaloid`. Host profiles and deployments need their own provenance records. |
| Physical MechArm270 station | [`IMECHackathon2026/`](../IMECHackathon2026/README.md) | Imported organizer baseline and local LeLab backend and frontend source, MechArm LeRobot adapter, `scripts/lelab_mcp.py`, camera bridges, PlukPlay launcher and presets, Stage 4 decoding, and station dependency locks. See the [LeLab log archive](archive/lelab/README.md) for run evidence. |
| MechArm digital twin | `simulation/mecharm/`, `Start MechArm Twin.command`, `Run Apple Harvest.command` | Latest local source awaits consolidation. The pinned standalone package contains the viewer and scripted harvest. See the [dashboard and experiment evidence](archive/digital-twin/README.md). |
| Data, learning, and evaluation | `data_processing/`, `data_processing/apple_pick_one/`, `data_processing/front_pick/` | Pending import of data preparation and review, teacher and corrective demonstrations, ACT and waypoint control, Stage 1–4 evaluation, reliability runner, and dashboard sources. Published controller snapshots are indexed with their releases. |
| Codex robotics plugin | `plugins/robotics/`, `.agents/plugins/marketplace.json`, `tools/` | Pending import of the adaptation, upstream source record, license, Studio bridge, and packaging scripts. The ZIP in `dist/` is a release artifact. |
| Project records | [`docs/apple-picking/`](apple-picking/README.md), [`RELEASE_NOTES.md`](../RELEASE_NOTES.md), [`runs/TEMPLATE.json`](../runs/TEMPLATE.json) | Tracked challenge pivot, team workflow, operating guides, decisions, and experiment handoffs. Original organizer material, station photos, and footage remain in their historical artifact locations. |

## Draft PR and local station

- The [patch file](../patches/lelab-tree-boundary/northstar-tree-boundary.patch) matches the draft byte for byte. The [24-pose CSV](../patches/lelab-tree-boundary/magnet-contact-poses.csv) has the same contents after line-ending normalization. The [local patch README](../patches/lelab-tree-boundary/README.md) adds the distinction between the distributable patch and the installed copy.
- The draft applies to organizer revision [`9f1ea82`](https://github.com/ArnavG07/IMECHackathon2026/tree/9f1ea824a9f17a9dd7af124c19d3fc14053f2c72) and records a provisional **15 mm** clearance. The [local station implementation](../IMECHackathon2026/mecharm/lerobot_robot_mecharm/tree_boundary.py) defines **0.5 mm**, below the documented 2.2 mm maximum plane-fit residual. Preserve both records and identify the active guard in hardware run metadata. The inventory makes no choice of physical calibration or deployment profile.
- The archive retains the exact original draft commit `ccb8bb61dcd3c310498b43a23bf107a4a3201e31` in its ancestry and preserves the local clarification in the patch README.

## Standalone twin and local overlap

- The standalone revision has **46 files**. Of these, **22** are byte-identical at the same path locally, **9** have different contents at the same path, and **15** have no same-path counterpart. The overlapping runtime differences include the harvest runner, batch runner, environment, model, scene generation, and station settings. The local tree also adds calibrated front/rim poses and physical-tree and webcam references.
- Ten of those 15 files are the URDF and nine COLLADA meshes. All ten match the files under [`IMECHackathon2026/lelab/frontend/public/mecharm-urdf/`](../IMECHackathon2026/lelab/frontend/public/mecharm-urdf/) byte for byte. That directory is the current local model builder’s input. Keep one authored copy and package it with the standalone distribution at build time.
- The other five files are `.python-version`, `AGENTS.md`, `licenses/LeLab-LICENSE.txt`, root `pyproject.toml`, and root `uv.lock`. Use them to recover the Python 3.12 and platform-specific setup, FFmpeg and optional policy dependencies, teammate handoff, and attribution. Reconcile this with the local `simulation/mecharm/pyproject.toml` and the separate station and ElRobot environments.

## Artifacts and dependencies outside the source tree

| Location | What to preserve |
| --- | --- |
| `data/front_pick_act/evaluation/` | Per-attempt results, session manifests, runtime snapshots, score audits, paired failure replays, and device-condition results. Start with `reliability/attempts.csv` and the session summaries. Keep media with the run ID and a durable access path. |
| `data/mecharm_twin/`, `data/real_apple_approaches/`, `data/apple_pick_one_*`, `data/background_augmentation_20261203/` | Simulation batches, demonstration provenance and split assignments, and rejected augmentation evidence. Preserve compact manifests and source revisions. Store large data and media with the relevant dataset or release. |
| Hugging Face and local policy folders | Pin model and dataset revisions, runtime source, evaluation and weight checksums. Capture the original scenario releases, later reliability revisions, and StartTrial1 separately. [Release index](../RELEASE_NOTES.md#release-and-evidence-index) |
| `dist/`, `output/`, frontend `dist/`, local environments and caches | Retain milestone replays, figures, and release archives as artifacts. Stage source selectively to avoid including generated frontend copies, Python package metadata, editor lockfiles, or machine-specific state. |
| Original Mac preparation bundle and station installations | The NormaCore setup and readiness reports are outside the checkout. Use the path and records in the [release notes](../RELEASE_NOTES.md#source-history-and-artifact-locations) to recover reproducible setup instructions. Record Wendy/Jetson deployment revisions where available. |

## Remaining source imports

1. Consolidate the current MechArm twin and recover the standalone install and packaging workflow, using the shared geometry already present in the station.
2. Add data and evaluation tools. Link host logs, simulator runs, and release receipts to source and model revisions where available.
3. Import the Codex robotics adaptation and package provenance. Add the project discussion index alongside the chronology and evidence already collected here.
