"""Tests for the Windows-friendly OAK-D UVC webcam bridge (no camera needed)."""

import importlib.util
from pathlib import Path

import pytest

dai = pytest.importorskip("depthai")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def bridge():
    spec = importlib.util.spec_from_file_location("oakd_uvc_bridge", ROOT / "scripts" / "oakd_uvc_bridge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "resolution,size,nodes",
    [
        ("1080p", (1920, 1080), ["ColorCamera", "UVC"]),
        ("720p", (1280, 720), ["ColorCamera", "UVC"]),
        ("480p", (640, 480), ["ColorCamera", "ImageManip", "UVC"]),
    ],
)
def test_pipeline_exposes_a_named_nv12_uvc_webcam(bridge, resolution, size, nodes):
    pipeline = bridge.build_pipeline(dai, resolution, 30, "OAKD-Virtual")
    uvc = pipeline.getBoardConfig().uvc
    assert (uvc.width, uvc.height) == size
    assert uvc.frameType == dai.ImgFrame.Type.NV12
    assert uvc.cameraName == "OAKD-Virtual"
    graph = pipeline.serializeToJson()["pipeline"]
    assert sorted(node[1]["name"] for node in graph["nodes"]) == nodes
    assert len(graph["connections"]) == len(nodes) - 1


def test_reports_missing_camera_without_opening_a_device(bridge, monkeypatch, capsys):
    monkeypatch.setattr(dai.Device, "getAllAvailableDevices", staticmethod(lambda: []))
    assert bridge.main(["--resolution", "480p"]) == 1
    assert "found no OAK-D" in capsys.readouterr().err


def test_default_resolution_is_720p(bridge):
    assert bridge.parse_args([]).resolution == "720p"
