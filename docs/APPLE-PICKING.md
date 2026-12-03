# Apple Picking at imec and WUR

The event description calls for learning from demonstrations, picking apples with a vacuum gripper on an artificial tree, and leaving pears and oranges in place. It lists several arms across the event but gives no model or control API for this track. [Event description](https://luma.com/hdg4ktrb)

## First on-site loop

1. Get the organizer’s starter code and identify the arm, controller, camera streams, vacuum command and feedback, demonstration export format and official stopping procedure. Record them in `config/event.local.json`.
2. Record one complete human demonstration using the event tools. Keep timestamps, camera view, arm state and actions, plus vacuum command and measured pressure or seal status when available. Confirm that the tool and camera share consistent frames and units.
3. Inspect the first export locally. Check recorded fields and counts before committing arm time to a large batch.

   ```bash
   ./foundation/inspect-demonstrations /path/to/first/export
   ```

4. Capture variations in apple position and viewpoint and include nearby distractors when the rules allow. Keep some placements separate for evaluation. Use the organizer’s example checkpoint and pipeline first if provided. ACT is a candidate once the dataset and robot adapter are compatible. [LeRobot ACT](https://huggingface.co/docs/lerobot/act)
5. Run one observed pick. Mark identify, approach, seal, detach, carry and release in the console as useful. Record whether the apple reached the deposit, whether a pear or orange moved, elapsed time, and the first phase that failed. Change one thing for the next trial.

## Mac operator console

```bash
./"Start Foundation.command" --event-notes
```

Open [Apple Picking Operator](http://127.0.0.1:8780). Start an attempt, mark phases, then finish it with an outcome. Use the attempt menu to reopen a trace and download its JSONL. The `northstar-operator` MCP offers `observe`, `camera_frame`, `episode_begin`, `episode_mark`, `episode_end`, `episode_history`, and `episode_read`. Trial data is stored locally in `data/foundation/apple/`. Press Ctrl+C in the launcher’s terminal before switching modes.

## Live Jetson feedback

Run the inventory helper once you have authorized SSH access.

```bash
./deploy/inspect-jetson USER@JETSON_HOST
```

Use the event’s robot driver, camera software and dataset recorder. For the Mac console, the prepared bridge can display a subset of its feedback without speaking the robot’s control protocol. Copy `deploy/apple_feedback.py` to the board. Have the official stack or a small adapter publish a `state.json` object and optionally `frame.jpg` in a dedicated directory. Update the files with atomic renames. Prefer one camera frame per known timestamp and include that timestamp in the state when available. Example state shape with placeholder values:

```json
{
  "observed_at": "2026-12-03T11:00:00+01:00",
  "phase": "seal",
  "target_class": "apple",
  "vacuum_commanded": true,
  "vacuum_kpa": null,
  "seal_detected": null,
  "tool_pose": null,
  "joints": null,
  "last_error": null
}
```

Run this on the Jetson, then open the Mac console in Jetson mode:

```bash
# Jetson
python3 apple_feedback.py /path/to/feedback

# Mac
./"Start Foundation.command" --jetson USER@JETSON_HOST
```

The Mac launcher forwards the bridge over SSH. The console displays the state file’s age and can attach a camera snapshot to a phase. The event tools run and record arm motion. If no adapter is available yet, the event notes mode works immediately and accepts the same results. The bridge and recording setup have not been exercised on an event board.

## First policy run

Prefer the event's training launch command and environment. If the event exports a LeRobot dataset and supports ACT, the minimal training invocation on the supplied CUDA machine is:

```bash
lerobot-train \
  --dataset.repo_id=local/apple_picking \
  --dataset.root=/path/to/apple_dataset \
  --policy.type=act \
  --policy.device=cuda \
  --policy.push_to_hub=false \
  --output_dir=outputs/train/apple-picking-act \
  --job_name=apple-picking-act
```

Use the event's deployment adapter to match the checkpoint to the camera keys, action order, vacuum channel, and rates. Compare on held-out placements with apples and distractors. Use the same outcome fields in the operator console as you compare demonstrations and policy runs.

## Other local tools

- Start Foundation without flags for the ElRobot MuJoCo rehearsal, which is a practice proxy for the debugging workflow. Its mesh, gripper, reach and dynamics are ElRobot’s.
- The pinned Generaloid environment, Station recorder with VP8/JPEG support, and Linux ARM64 Station download are available if the hardware team confirms that Station and ElRobot are relevant. The previous Station route is an explicit `--elrobot-station USER@JETSON_HOST` option. [Previous Jetson prep](../deploy/README.md)
- The supplied track’s controls, camera calibration, training environment and learned policy can be wired once its starter material is available. The console works as a standalone evidence log in the meantime.
