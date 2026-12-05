"""Follow the local LeRobot trainer and publish its final checkpoint."""
import json
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone

from policy_release import publish


def follow(run):
    dest = run / "dashboard/status.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    source = json.loads((run / "source.json").read_text())
    recipe = json.loads((run / "train.json").read_text())
    target = source["steps"]
    status = {"step": 0, "target": target, "stage": "Training", "loss": None,
              "checkpoint": 0, "eta": None, "url": None, "loss_series": [],
              "log_every": recipe["log_freq"], "save_every": recipe["save_freq"]}
    with (run / "training.log").open("rb") as log:
        pending = ""
        while True:
            data = pending + log.read().decode(errors="replace")
            lines = re.split(r"[\r\n]", data)
            pending = lines.pop()
            finished = False
            for line in lines:
                match = re.search(r"(\d+)/" + str(target) + r" \[[^\]<]+<([^,\]]+)", line)
                if match:
                    status.update(step=int(match[1]), eta=match[2])
                match = re.search(r"loss:([\d.,eE+-]+)", line)
                if match:
                    status["loss"] = match[1]
                    status["loss_series"].append([status["step"], float(match[1])])
                if "Traceback (most recent call last)" in line:
                    status["stage"] = "Training interrupted"
                if "End of training" in line:
                    finished = True
            last = run / "training/checkpoints/last/training_state/training_step.json"
            if last.exists():
                status["checkpoint"] = json.loads(last.read_text())["step"]
            stop_file = run / "stop.json"
            if stop_file.exists():
                stop = json.loads(stop_file.read_text())
                status.update(step=stop["step"], eta=None, stage="Stopped · checkpoint saved")
                status["loss_series"] = [p for p in status["loss_series"] if p[0] <= stop["step"]]
                if status["loss_series"]:
                    status["loss"] = f'{status["loss_series"][-1][1]:.3f}'
                receipt = run / "upload_receipt.json"
                if receipt.exists():
                    status.update(url=json.loads(receipt.read_text())["url"], stage="Stopped · checkpoint published")
                finished = False
            if finished:
                status.update(step=target, eta=None, stage="Uploading")
            status["updated"] = datetime.now(timezone.utc).isoformat()
            tmp = dest.with_suffix(".tmp")
            tmp.write_text(json.dumps(status))
            tmp.replace(dest)
            if status["stage"] == "Training interrupted" or stop_file.exists():
                return
            if finished:
                try:
                    publish(run)
                except Exception as error:
                    status["stage"] = "Trained locally · publication pending"
                    print(str(error), flush=True)
                else:
                    receipt = json.loads((run / "upload_receipt.json").read_text())
                    status.update(stage="Published", url=receipt["url"])
                tmp.write_text(json.dumps(status))
                tmp.replace(dest)
                return
            time.sleep(8)


if __name__ == "__main__":
    follow(Path(sys.argv[1]).resolve())
