"""Boundary cases for independent seal and deposit evidence. No hardware connections."""
import unittest
from types import SimpleNamespace

from lelab.stage4 import Stage4Decoder
from lerobot_robot_mecharm.pick_feedback import BasketEvidence, verified_seal


class ContactEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.samples = [dict(time_s=i / 500, pump_on=True, force_n=.1, segments=2, span_mm=3., gap_mm=0.)
                        for i in range(51)]

    def test_exact_dwell_and_seal_edge(self):
        self.assertTrue(verified_seal(self.samples, .1, .002))
        for rows, edge in [(self.samples[1:], .1), (self.samples, .098), (self.samples, .12),
                           (self.samples[:25] + self.samples[26:], .1), ([], .1)]:
            with self.subTest(edge=edge, count=len(rows)):
                self.assertFalse(verified_seal(rows, edge, .002))

    def test_each_sample_carries_load(self):
        for key, value in [("segments", 1), ("force_n", 0), ("force_n", float("nan")),
                           ("gap_mm", .001), ("span_mm", 2.99), ("pump_on", False)]:
            with self.subTest(key=key):
                samples = self.samples.copy()
                samples[25] = dict(samples[25], **{key: value})
                self.assertFalse(verified_seal(samples, .1, .002))

    def test_no_positive_edge_from_command_or_old_observation(self):
        decoder = Stage4Decoder.__new__(Stage4Decoder)
        decoder.started, decoder.last_reading, decoder.seal_edge, decoder.selected = 0., None, None, "M6"
        decoder.policy = SimpleNamespace(stage=3, spec={"release_stage": 15})
        for feedback in [{"pump": True}, {"sampled_at": .1, "vacuum_sealed": True},
                         {"sampled_at": 1., "vacuum_sealed": True, "seal_time_s": .95}]:
            with self.assertRaises(ValueError):
                decoder.decode({"encoder_sample_s": 1.}, {"mount_id": "M6"}, now=1., feedback=feedback)
        with self.assertRaisesRegex(ValueError, "joint observation"):
            decoder.decode({"encoder_sample_s": 0.}, {"mount_id": "M6"}, now=1., feedback={})


class DepositEvidenceTests(unittest.TestCase):
    def test_containment_and_elapsed_time(self):
        evidence = BasketEvidence(0, 1 / 30)
        def capture(i, **changes):
            event = dict(inside_red=True, settled=True, detached=True, withdrawal_mm=20.)
            evidence.observe(i / 30, **{**event, **changes})
        for i in range(30):
            capture(i)
        self.assertFalse(evidence.confirmed(29 / 30))
        capture(30)
        self.assertTrue(evidence.confirmed(1.))
        self.assertFalse(evidence.confirmed(1.2))
        capture(31, settled=False)
        self.assertFalse(evidence.confirmed(31 / 30))
        for i in range(32, 63):
            capture(i)
        self.assertTrue(evidence.confirmed(62 / 30))
        capture(63, inside_red=False)
        for i in range(64, 100):
            capture(i)
        self.assertFalse(evidence.confirmed(99 / 30))

    def test_missing_frames_attachment_and_withdrawal(self):
        for mode in ("missing", "attached", "short withdrawal"):
            with self.subTest(mode=mode):
                evidence = BasketEvidence(0, 1 / 30)
                for i in range(34):
                    if mode == "missing" and i == 2:
                        continue
                    evidence.observe(i/30, inside_red=True, settled=True,
                                     detached=mode != "attached", withdrawal_mm=19.9 if mode=="short withdrawal" else 20.)
                self.assertFalse(evidence.confirmed(33 / 30))
