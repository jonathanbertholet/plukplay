"""Small atomic progress journal shared by collection, review, packaging and upload."""
import fcntl
import itertools
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = os.environ.get("NORTHSTAR_PICK_RELEASE", "v1")
if RELEASE not in {"v1", "v2", "synthetic_v1"}:
    raise ValueError(f"Unknown dataset release {RELEASE}")
TARGET = 40 if RELEASE == "v1" else 1000
CELLS = tuple(itertools.product(("upper","lower"),("original","swapped"),("empty","prefilled")))
JOB = ROOT / f"data/apple_pick_one_{RELEASE}"
DASH = JOB / "dashboard"
STAGE = JOB / "staging"
REPO = f"jonathanb582/mecharm270_apple_pick_one_{RELEASE}"
SOURCE = "jonathanb582/set_clean_20261203_131039"
REV = "84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5"
TASK = "Pick one apple from the tree and place it in the red basket."


def update(stage, message, **fields):
    DASH.mkdir(parents=True, exist_ok=True)
    file = DASH / "progress.json"
    with (JOB / "progress.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(file.read_text()) if file.exists() else {"events": [], "cells": {}, "target": TARGET}
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        cell = fields.pop("new_cell", None)
        if cell:
            data["cells"][cell] = data["cells"].get(cell, 0) + 1
            data["accepted"] = sum(data["cells"].values())
        if fields.pop("failed_attempt", False):
            data["rejected"] = data.get("rejected", 0) + 1
        data.update(fields, updated=now)
        data["events"].append({"at": now, "stage": stage, "message": message})
        data["events"] = data["events"][-160:]
        tmp = file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(file)
    print(message, flush=True)
