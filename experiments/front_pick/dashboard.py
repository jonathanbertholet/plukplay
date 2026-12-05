"""Serve the front-pick experiment dashboard from local run artifacts."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("NORTHSTAR_FRONT_PICK_OUTPUT", ROOT/"data/front_pick_act")).resolve()
HTML = Path(__file__).with_name("dashboard.html")


def load(path, fallback=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return fallback


def snapshot():
    demos, trials, arms = [], [], {}
    for file in sorted((DATA/"demos").glob("[0-9]*/manifest.json")):
        row = load(file)
        if not row:
            continue
        for c in row["clips"]:
            demos.append({"seed":row["seed"],"mount":c["mount"],"frames":c["frames"],
                          "video":f"/media/demos/{row['seed']}/{c['video']}",
                          "angle":round(c["front_angles_deg"]["cup_axis"],1),"time":file.stat().st_mtime})
    for name in ("real_only","mixed"):
        folder = DATA/"policies"/name
        file = folder/"loss.jsonl"
        history = []
        if file.is_file():
            for line in file.read_text().splitlines():
                try:
                    history.append(json.loads(line))
                except ValueError:
                    pass
        checkpoints = [s for s in (1000,2000,5000) if (folder/f"{s:05d}"/"model.safetensors").is_file()]
        arms[name] = {"loss":history,"step":history[-1]["step"] if history else 0,"checkpoints":checkpoints,
                      "time":file.stat().st_mtime if file.is_file() else None}
    files = (path for split in ("validation","test")
             for path in (DATA/"evaluation"/split).glob("*/*/[0-9]*/result.json"))
    for path in files:
        row = load(path)
        if row:
            trials.append({**{k:row[k] for k in ("split","mode","step","seed","status","selected_mounts",
                                                   "collected_at_end","nonapple_picks","min_tip_to_selected_center_mm")},
                           "video":"/media/"+str(path.with_name("rollout.mp4").relative_to(DATA)),
                           "time":path.stat().st_mtime})
    trials.sort(key=lambda t:t["time"],reverse=True)
    physical = load(ROOT/"data/real_apple_approaches/manifest.json",{}).get("clips",[])
    benchmark = load(ROOT/"data/mecharm_twin/batches/20261203-203828-396729/summary.json",{})
    audit = load(DATA/"demos/replay-audit.json",[])
    return {"now":datetime.now(timezone.utc).isoformat(),"demos":demos,"trials":trials,"arms":arms,
            "real_train":sum(c["split"]=="train" for c in physical),"recovered":len(physical),
            "expert_passed":benchmark.get("passed"),"expert_layouts":benchmark.get("episodes"),
            "expert_apples":benchmark.get("deposits"),"audit_count":len(audit),
            "comparison":load(DATA/"comparison.json"),"demo_manifest":(DATA/"demos/manifest.json").is_file()}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if args and isinstance(args[0],str) and "/api/status" in args[0]:
            return
        super().log_message(fmt,*args)

    def serve(self, head=False):
        route = unquote(urlsplit(self.path).path)
        if route == "/api/status":
            data = json.dumps(snapshot(),allow_nan=False).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            if not head:
                self.wfile.write(data)
            return
        if route == "/":
            path = HTML
        elif route in ("/briefing/apple-picking-success.pdf", "/briefing/apple-picking-success.svg"):
            path = ROOT / "output/pdf" / Path(route).name
        elif route in ("/comparison.json","/demos/manifest.json"):
            path = DATA/route[1:]
        elif route.startswith("/media/"):
            path = (DATA / route.removeprefix("/media/")).resolve()
            if not path.is_relative_to(DATA) or path.suffix!=".mp4" or path.relative_to(DATA).parts[0] not in ("demos","evaluation"):
                self.send_error(404)
                return
        else:
            self.send_error(404)
            return
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        lo,hi = 0,size-1
        byte_range = self.headers.get("Range")
        if byte_range:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)",byte_range)
            if not m or not any(m.groups()):
                self.send_error(416)
                return
            if m[1]:
                lo = int(m[1])
                hi = min(hi,int(m[2])) if m[2] else hi
            else:
                lo = max(0,size-int(m[2]))
            if lo>hi:
                self.send_response(416)
                self.send_header("Content-Range",f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if byte_range else 200)
        self.send_header("Content-Type",mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Content-Length",str(hi-lo+1))
        self.send_header("Accept-Ranges","bytes")
        if byte_range:
            self.send_header("Content-Range",f"bytes {lo}-{hi}/{size}")
        self.end_headers()
        if not head:
            try:
                with path.open("rb") as f:
                    f.seek(lo)
                    remaining = hi-lo+1
                    while remaining:
                        chunk = f.read(min(remaining,256*1024))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining-=len(chunk)
            except (BrokenPipeError,ConnectionResetError):
                return

    def do_GET(self):
        self.serve()

    def do_HEAD(self):
        self.serve(head=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",default=8794,type=int)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        print(f"Dashboard listening at http://127.0.0.1:{server.server_port}/",flush=True)
        server.serve_forever()
