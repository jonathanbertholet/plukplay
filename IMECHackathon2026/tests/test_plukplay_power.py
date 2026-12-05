"""Offline ACT regressions. Real recorded pixels and SDK packets, simulated encoders and sensors."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np
import torch
from pymycobot import MechArm270 as SDK
from pymycobot.error import calibration_parameters

from lelab.plukplay_power import HarvestFeedback, Stage4Decoder, check_camera_rate, execute, plukplay_checkpoint
from lelab.stage4 import WORKSPACE, frame_registration, recorded_mount_pixels
from lerobot_robot_mecharm import MechArm270, MechArm270Config

PIXELS = WORKSPACE / "data/clean_set_magnet_map_152304/magnet_contact_poses.csv"
CLIPS = WORKSPACE / "data/real_apple_approaches/train"


def recorded(clip):
    folder = CLIPS / clip
    reader = cv2.VideoCapture(str(folder / "approach.mp4"))
    try:
        ok, bgr = reader.read()
        if not ok:
            raise ValueError(f"Missing recorded frame in {folder}")
        with np.load(folder / "joints.npz") as joints:
            return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), joints["state"][0, :6].astype(float)
    finally:
        reader.release()


class Station:
    def __init__(self, directory, q, rgb):
        self.now = 10.
        self.rgb = rgb
        self.q = list(q)
        self.writes = []
        self.outputs = []
        self.moving = True
        self.robot = MechArm270(MechArm270Config(port="offline", calibration_dir=Path(directory),
                                calibration_verified=True, policy_control=True, pump_enabled=True,
                                allow_experimental_motion=True))
        # Use the SDK's real packet encoding. Only its transport is replaced.
        sdk = SDK.__new__(SDK)
        sdk.thread_lock = False
        sdk.calibration_parameters = calibration_parameters
        sdk._write = self.write
        sdk.get_angles = self.read
        sdk.set_basic_output = lambda pin, value: self.outputs.append((pin, value))
        sdk.stop = lambda: None
        self.robot._controller = sdk
        self.robot._policy_time = self.clock
        self.robot._setpoint = list(q)
        self.robot._pump_state = False
        self.robot.cameras = {"standing_cam": self}
        self.is_connected = True

    def async_read(self):
        return self.rgb

    def read(self):
        self.now += .006
        return self.q.copy()

    def write(self, packet):
        assert packet[3] == 0x22 and packet[-1] == 0xfa
        q = np.array(struct.unpack(">6h", bytes(packet[4:16]))) / 100
        assert np.max(np.abs(q - self.q)) <= 2.000001
        assert packet[-2] <= 3
        assert not self.writes or self.now - self.writes[-1][0] >= .30
        self.writes.append((self.now, q))
        if self.moving:
            self.q = list(q)

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Instrument(HarvestFeedback):
    """Deterministic sensor fixture for exercising controller transitions and USB exhaust latency."""
    def __init__(self, rig, decoder, remaining):
        super().__init__("unused")
        self.rig, self.policy, self.remaining = rig, decoder.policy, remaining
        self.edge = self.contact_since = self.target = None
        self.drops = set()

    def snapshot(self):
        now = self.rig.now
        p = self.policy
        mount = p.target_mount
        if mount != self.target:
            self.target = mount
            self.edge = self.contact_since = None
        if mount and self.rig.robot.pump_commanded and p.spec["phases"][p.stage] == "contact":
            if np.max(np.abs(p.plan[p.stage, :6]*90 - self.rig.q)) < .65:
                if self.contact_since is None:
                    self.contact_since = now
                if now - self.contact_since >= .11 and self.edge is None:
                    self.edge = now
        if self.edge and not self.rig.robot.pump_commanded:
            self.drops.add(mount)
            self.rig.rgb = self.remaining
        sealed = self.edge is not None and mount not in self.drops
        basket = {m: dict(inside_red=True, settled=True, detached=True, withdrawal_mm=25.)
                  for m in self.drops}
        period = .05
        history = [dict(sampled_at=tick*period, basket=basket)
                   for tick in range(int(now/period)-30, int(now/period)+1)]
        rows = [dict(time_s=self.edge - i*.01, pump_on=True, force_n=.15,
                     segments=2, span_mm=4., gap_mm=0.) for i in reversed(range(12))] if sealed else []
        return dict(sampled_at=now, vacuum_sealed=sealed, seal_time_s=self.edge, sample_period_s=.01,
                    rim_trace=rows, basket=basket, basket_history=history,
                    basket_period_s=period, over_red={mount: True})


class PoweredTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.single, cls.measured = recorded("real_00-04")
        cls.double, _ = recorded("real_10-01")
        cls.pixels = recorded_mount_pixels(PIXELS)

    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LELAB_MECHARM_TREE_BOUNDARY="northstar-20261203"))

    def run_mode(self, scenario, mode, *, moving=True, check_lease=lambda: None):
        single = mode == "step"
        rgb = self.double if scenario == 4 else self.single
        # The full mode uses a synthetic, clear fixture laid out in joint space.
        # These fixtures are never written to a station calibration file.
        q = self.measured if single else [-100., 30., -60., 0., 0., 0.]
        rig = Station(self.directory, q, rgb)
        rig.moving = moving
        decoder = Stage4Decoder(plukplay_checkpoint(scenario))
        decoder.policy.contact_recovery = False
        instrument = Instrument(rig, decoder, self.single) if mode == "run" else None
        poses = {"drop.1": [-95, 29, -59, -1, 0, 0], "drop.2": [-98, 29, -59, -1, 0, 0]}
        for mount in ["M4", "M6"]:
            wrist = -65 if mount == "M4" else 0
            poses[f"{mount}.approach"] = [-97, 30, -60, 0, wrist, 0]
            for appearance in ("apple_1", "apple_2"):
                poses[f"{mount}.{appearance}.contact"] = [-94, 31, -59, 1, wrist, 0]
        with patch("lerobot_robot_mecharm.pump.time.sleep", rig.sleep):
            execute(rig.robot, decoder, scenario, {"mount_pixels": self.pixels, "poses": poses}, instrument,
                    420, lambda obs: None, clock=rig.clock, sleep=rig.sleep,
                    single_step=single, check_lease=check_lease)
        self.assertTrue(rig.writes)
        if single:
            self.assertEqual(len(rig.writes), 1)
        if instrument:
            self.assertEqual(instrument.drops, {"M4", "M6"} if scenario == 4 else {"M6"})
            self.assertEqual(decoder.policy.pick_count, len(instrument.drops))
            self.assertFalse(rig.robot.pump_commanded)
        else:
            self.assertFalse(rig.outputs)
        return len(rig.writes)

    def test_four_checkpoints_one_packet_and_encoder_motion(self):
        for stage in range(1, 5):
            with self.subTest(stage=stage):
                self.run_mode(stage, "step")

    def test_four_checkpoints_taught_standoff(self):
        for stage in range(1, 5):
            with self.subTest(stage=stage):
                self.run_mode(stage, "approach")

    def test_four_complete_instrumented_routes(self):
        for stage in range(1, 5):
            with self.subTest(stage=stage):
                count = self.run_mode(stage, "run")
                print(f"Scenario {stage}: {count} simulated USB angle packets", flush=True)

    def test_encoder_stall_and_operator_loss(self):
        with self.assertRaisesRegex(TimeoutError, "encoders did not confirm"):
            self.run_mode(1, "step", moving=False)
        def lost():
            raise RuntimeError("operator disconnected")
        with self.assertRaisesRegex(RuntimeError, "operator disconnected"):
            self.run_mode(1, "approach", check_lease=lost)

    def test_bad_station_registration_prevents_writes(self):
        swapped = {**self.pixels, "M1": self.pixels["M6"], "M6": self.pixels["M1"]}
        with self.assertRaises(ValueError):
            frame_registration(swapped)
        rig = Station(self.directory, self.measured, self.double)
        decoder = Stage4Decoder(plukplay_checkpoint(4))
        station = {"mount_pixels": self.pixels, "poses": {"M4.approach": self.measured}}
        instrument = Instrument(rig, decoder, self.single)
        with self.assertRaisesRegex(ValueError, "M6.approach"):
            execute(rig.robot, decoder, 4, station, instrument, 420, lambda obs: None,
                    clock=rig.clock, sleep=rig.sleep)
        with self.assertRaisesRegex(ValueError, "detected"):
            execute(rig.robot, decoder, 1, station, None, 420, lambda obs: None,
                    clock=rig.clock, sleep=rig.sleep, single_step=True)
        self.assertFalse(rig.writes)

    def test_stale_feedback_and_missing_release_history(self):
        path = Path(self.directory) / "state.json"
        feedback = HarvestFeedback(path)
        path.write_text(json.dumps(dict(sampled_at=1., vacuum_sealed=False)))
        with self.assertRaisesRegex(ValueError, "stale"):
            feedback.read(lambda: 1.2)
        feedback.arm_release("M6", .1, .05)
        with self.assertRaisesRegex(ValueError, "Missing measured detachment"):
            feedback.read(lambda: 1.)

    def test_camera_rate_observes_distinct_deliveries(self):
        class Camera:
            fps = 60.
            count = 0
            duplicate = False

            def async_read(self):
                self.count += 1
                frame = np.zeros((480, 640, 3), dtype=np.uint8)
                frame[0, 0, 0] = (self.count // (2 if self.duplicate else 1)) % 255
                return frame

        cam = Camera()
        check_camera_rate(cam, lambda: None, lambda: cam.count / 60, required_fps=60)
        cam.duplicate = True
        with self.assertRaisesRegex(ValueError, "distinct frames"):
            check_camera_rate(cam, lambda: None, lambda: cam.count / 60, required_fps=60)
        check_camera_rate(cam, lambda: None, lambda: cam.count / 60, required_fps=30)
        with self.assertRaisesRegex(ValueError, "distinct frames"):
            check_camera_rate(cam, lambda: None, lambda: cam.count / 30, required_fps=30)
        cam.fps = 30.
        with self.assertRaisesRegex(ValueError, "negotiated 30"):
            check_camera_rate(cam, lambda: None, required_fps=60)
        cam.duplicate = False
        check_camera_rate(cam, lambda: None, lambda: cam.count / 30, required_fps=30)


def simulated_worker():
    """Child-process entry point. Replace device construction before the worker starts."""
    import sys
    import time
    from lelab import plukplay_power
    from lerobot_robot_mecharm import camera

    rgb, q = recorded("real_00-04")
    settings = json.loads(sys.argv[1])
    checkpoint = Path(settings["checkpoint"])
    if (checkpoint / "recorded-station.json").is_file():
        # Reproject the recorded M6 fixture into the calibrated board view.
        # Episode 7 is a measured start with a visible M6 in the calibrated twin.
        calibration = json.loads((checkpoint / "recorded-station.json").read_text())
        original = frame_registration(recorded_mount_pixels(PIXELS))
        current = frame_registration(calibration["mount_pixels"])
        rgb = cv2.warpPerspective(rgb, np.linalg.solve(current, original), (640, 480))
        q = calibration["episode_joints_deg"]["7"]
    rig = Station(os.environ["HF_LEROBOT_HOME"], q, rgb)
    sdk = rig.robot._controller
    sdk.is_power_on = lambda: 1
    sdk.is_moving = lambda: 0
    sdk.close = lambda: None

    def fake_open(port, baudrate):
        assert port == "simulated-usb" and baudrate == 115200
        return sdk

    class Camera:
        def __init__(self, config, *, negotiate_fps):
            import sys
            assert negotiate_fps and config.index_or_path == 7 and config.fps == 60
            station_cam = json.loads(sys.argv[1])["cameras"]["standing_cam"]
            self.delivery_fps = station_cam.get("source_fps", config.fps)
            self.fps, self.is_connected, self.count = 60., False, 0

        def connect(self):
            self.started = time.perf_counter()
            self.is_connected = True

        def disconnect(self):
            self.is_connected = False

        def async_read(self):
            deadline = self.started + (self.count + 1) / self.delivery_fps
            time.sleep(max(0., deadline - time.perf_counter()))
            # The camera runs independently of the consumer and drops missed frames.
            self.count = max(self.count + 1, int((time.perf_counter() - self.started) * self.delivery_fps))
            frame = rgb.copy()
            frame[0, 0, 0] = self.count % 255
            return frame

    with (patch("pymycobot.MechArm270", fake_open),
          patch.object(camera, "AVFoundationCamera", Camera)):
        plukplay_power.main()
    assert len(rig.writes) == 1


class LocalLaunchTest(unittest.TestCase):
    def test_load_failure_saved_before_worker_start(self):
        import sys
        bundle = WORKSPACE / "IMECHackathon2026"
        with patch.object(sys, "path", [str(bundle / "scripts"), *sys.path]):
            import plukplay
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HF_LEROBOT_HOME=tmp):
            with (patch.object(sys, "argv", ["plukplay.py", "load", "1"]),
                  patch.object(plukplay.client, "request", side_effect=RuntimeError("test: localhost offline"))):
                try:
                    self.assertEqual(plukplay.main(), 1)
                    logs = list(Path(tmp).glob("inference_logs/*-load.log"))
                    self.assertEqual(len(logs), 1)
                    self.assertIn("Scenario 1 — test: localhost offline", logs[0].read_text())
                finally:
                    for handler in plukplay.log.handlers[:]:
                        handler.close()
                        plukplay.log.removeHandler(handler)

    def test_authenticated_start_worker_heartbeat_and_completion(self):
        self._exercise_launch(dashboard=False)

    def test_dashboard_import_start_worker_heartbeat_and_completion(self):
        self._exercise_launch(dashboard=True)

    def test_recorded_start_dashboard_launches_selected_m6_checkpoint(self):
        self._exercise_launch(dashboard=True, profile="starttrial1")

    def _exercise_launch(self, *, dashboard, profile="sim"):
        import subprocess
        import sys
        import time

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from lelab import mcp_access, mcp_api, rollout
        from lelab import server
        from lelab.jobs import JobRegistry
        from lelab.plukplay_releases import PLUKPLAY_SCENARIOS, STARTTRIAL1_SCENARIOS
        releases = STARTTRIAL1_SCENARIOS if profile == "starttrial1" else PLUKPLAY_SCENARIOS

        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HF_LEROBOT_HOME=str(tmp), HF_HUB_OFFLINE="1",
                                     LELAB_MECHARM_TREE_BOUNDARY="northstar-20261203"))
        token = tmp / "token"
        token.write_text("test-only-token")
        self.enterContext(patch.object(mcp_access, "TOKEN_PATH", token))
        robot_record = dict(robot_type="mecharm270", calibration_verified=True, follower_port="simulated-usb",
                       follower_config="mecharm270", cameras=[dict(name="standing_cam", device_name="OAKD-Virtual",
                       width=640, height=480, fps=60, backend="AVFOUNDATION")])
        self.enterContext(patch.object(mcp_api, "get_robot_record", return_value=robot_record))
        app = FastAPI()
        def camera_inventory():
            return {"cameras": [{"index": 7, "name": "OAKD-Virtual"}]}
        if dashboard:
            robot_record["cameras"][0]["source_fps"] = 30
            self.enterContext(patch.object(server, "get_available_cameras", camera_inventory))
            self.enterContext(patch.object(server, "job_registry", JobRegistry(tmp / "jobs")))
            # Mount the production routes without running unrelated startup services.
            app.router.routes.extend(server.app.router.routes)
        else:
            app.include_router(mcp_api.create_router(None, camera_inventory))
        client = self.enterContext(TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 1234)))
        client.headers["authorization"] = "Bearer test-only-token"
        original_popen = subprocess.Popen
        # Run the actual launcher command under a child that installs simulated
        # USB/camera constructors. Every other child command fails this test.
        def spawn(command, **kwargs):
            self.assertEqual(command[1:3], ["-m", "lelab.plukplay_power"])
            self.assertEqual(Path(json.loads(command[3])["checkpoint"]).name, releases[1])
            code = ("import sys; sys.path.insert(0, " + repr(str(Path(__file__).parent.resolve())) +
                    "); from test_plukplay_power import simulated_worker; simulated_worker()")
            return original_popen([sys.executable, "-c", code, command[3]], **kwargs)
        self.enterContext(patch.object(rollout.subprocess, "Popen", spawn))
        options = dict(mode="step", same_camera_setup=True)
        if dashboard:
            os.environ.pop("LELAB_MECHARM_TREE_BOUNDARY")
            options["registered_tree_confirmed"] = True
            del client.headers["authorization"]
            client.headers["origin"] = "http://localhost:8000"
            imports = {}
            for scenario, slug in releases.items():
                with patch("lelab.jobs._generate_job_id", return_value="same-second-import"):
                    job = server.job_registry.register_imported(f"plukplay/{slug}")
                imports[scenario] = job.id
                cfg = client.get(f"/jobs/{job.id}/checkpoints/0/policy-config").json()
                self.assertEqual(cfg["plukplay_scenario"], scenario)
                self.assertEqual(cfg["image_features"], {"standing_cam": {"width": 640, "height": 480}})
                release = client.get(f"/plukplay/releases/{scenario}", params={"profile": profile})
                self.assertEqual(release.json(), cfg)
                self.assertEqual(release.headers["cache-control"], "no-store")
            for scenario, job_id in imports.items():
                self.assertEqual(client.get(f"/jobs/{job_id}/checkpoints/0/policy-config").json()["plukplay_scenario"], scenario)
            self.assertEqual(client.get("/plukplay/releases/5").status_code, 404)
            endpoint = "/start-inference"
            body = dict(robot_name="Robot", interlock_confirmed=True, calibration_verified=True,
                        robot_type="mecharm270", follower_port="simulated-usb", follower_config="mecharm270",
                        home_before_start=False, policy_ref=f"plukplay/{releases[1]}@root", plukplay=options)
            for missing in ("plukplay", "robot_name"):
                old_request = {key: value for key, value in body.items() if key != missing}
                rejected = client.post(endpoint, json=old_request)
                self.assertEqual(rejected.status_code, 422)
                self.assertIn(missing, rejected.json()["detail"])
                route = "/plukplay/1?profile=starttrial1" if profile == "starttrial1" else "/plukplay/1"
                self.assertIn("http://localhost:8000" + route, rejected.json()["detail"])
                self.assertFalse(rollout.inference_active)
            for override in (dict(robot_type="so101"), dict(home_before_start=True),
                             dict(plukplay=dict(mode="run")), dict(interlock_confirmed=False),
                             dict(plukplay={**options, "registered_tree_confirmed": False})):
                self.assertGreaterEqual(client.post(endpoint, json={**body, **override}).status_code, 400)
        else:
            for scenario in range(1, 5):
                result = client.post(f"/mcp/plukplay/{scenario}/load")
                self.assertEqual(result.status_code, 200, result.text)
            endpoint = "/mcp/plukplay/1/start"
            body = dict(robot_name="Robot", interlock_confirmed=True, **options)
            for override in (dict(interlock_confirmed=False), dict(mode="run")):
                self.assertGreaterEqual(client.post(endpoint, json={**body, **override}).status_code, 400)
        result = client.post(endpoint, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        run_id = result.json()["run_id"]
        log = Path(result.json()["log_path"])
        def heartbeat():
            if dashboard:
                return client.post("/inference/heartbeat", json={"run_id": run_id})
            return client.post(f"/mcp/plukplay/runs/{run_id}/heartbeat")
        try:
            self.assertEqual(client.post(endpoint, json=body).status_code, 409)
            wrong_stop = (client.post("/inference/stop", json={"run_id": "other"}) if dashboard else
                          client.post("/mcp/plukplay/runs/other/stop"))
            self.assertEqual(wrong_stop.status_code, 409)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                response = heartbeat()
                self.assertEqual(response.status_code, 200, response.text)
                if not response.json()["inference_active"]:
                    break
                time.sleep(.25)
            self.assertEqual(response.json().get("exit_code"), 0, log.read_text())
            self.assertIn("Encoder confirmed ACT motion for M6", log.read_text())
            self.assertIn("ACT loaded on cpu", log.read_text())
            self.assertIn("USB connected and encoders read", log.read_text())
            self.assertIn("distinct frames/s delivered", log.read_text())
            self.assertIn(f"{30 if dashboard else 60} fps requested", log.read_text())
            self.assertEqual(heartbeat().json(), response.json())
        finally:
            if rollout.inference_active:
                rollout.handle_stop_inference(plukplay_id=run_id)
