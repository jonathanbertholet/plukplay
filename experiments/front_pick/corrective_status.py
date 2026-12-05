"""Publish correction progress to the live comparison, keeping baseline results intact."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("NORTHSTAR_FRONT_PICK_OUTPUT", ROOT/"data/front_pick_act")).resolve()


def update_report(change):
    with (DATA/".corrective.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = DATA/"comparison.json"
        report = json.loads(path.read_text()) if path.exists() else {}
        change(report)
        with tempfile.NamedTemporaryFile(mode="w", dir=DATA, delete=False) as tmp:
            json.dump(report, tmp, indent=2)
        Path(tmp.name).replace(path)


def publish(message=None, group=None, key=None, record=None):
    def edit(report):
        work = report.setdefault("corrective_work", {})
        if message:
            work["status"] = message
        if group:
            work.setdefault(group, {})[key] = record
        work["updated"] = datetime.now(timezone.utc).isoformat()
    update_report(edit)
