"""Tests for the isolated LeLab launcher."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="launch.sh needs bash (Linux/macOS, or Git Bash)")

ROOT = Path(__file__).resolve().parents[1]


def test_python_launcher_help_outside_project(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "launch.py"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Run LeLab" in result.stdout


@needs_bash
def test_shell_launcher_help_outside_project(tmp_path):
    env = os.environ.copy()
    env.pop("CONDA_PREFIX", None)
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["bash", str(ROOT / "launch.sh"), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Run LeLab" in result.stdout


def test_stop_flag_cannot_terminate_unrelated_processes():
    result = subprocess.run(
        [sys.executable, str(ROOT / "launch.py"), "--stop"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "unrelated processes" in result.stderr


def _load_launcher(monkeypatch, tmp_path, bridge_source):
    """Import launch.py with its bridge script replaced by ``bridge_source``."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("lelab_launch_under_test", ROOT / "launch.py")
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "oakd_bridge.py").write_text(bridge_source)
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "BRIDGE_READY_TIMEOUT_S", 5.0)
    return launcher


def test_oakd_bridge_is_not_started_without_a_prepared_device(monkeypatch, tmp_path):
    launcher = _load_launcher(monkeypatch, tmp_path, "raise SystemExit(1)\n")
    monkeypatch.delenv("LELAB_OAKD_VIDEO_DEV", raising=False)
    assert launcher.start_oakd_bridge() is None


def test_oakd_bridge_runs_until_stopped(monkeypatch, tmp_path, capsys):
    launcher = _load_launcher(
        monkeypatch,
        tmp_path,
        "import sys, time\n"
        "print('OAKD_BRIDGE_READY streaming OAK-D to', sys.argv[sys.argv.index('--device') + 1], flush=True)\n"
        "time.sleep(60)\n",
    )
    monkeypatch.setenv("LELAB_OAKD_VIDEO_DEV", "/dev/video9")
    bridge = launcher.start_oakd_bridge()
    assert bridge is not None and bridge.poll() is None
    launcher.stop_oakd_bridge(bridge)
    assert bridge.poll() is not None
    out = capsys.readouterr().out
    assert "choose camera index 9" in out
    assert "OAK-D bridge stopped" in out


def test_failed_oakd_bridge_does_not_block_lelab(monkeypatch, tmp_path, capsys):
    launcher = _load_launcher(
        monkeypatch, tmp_path, "print('DepthAI found no OAK-D device.')\nraise SystemExit(1)\n"
    )
    monkeypatch.setenv("LELAB_OAKD_VIDEO_DEV", "/dev/video9")
    assert launcher.start_oakd_bridge() is None
    assert "starts without the OAK-D" in capsys.readouterr().out


@needs_bash
def test_no_camera_setup_flag_never_calls_sudo(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "sudo-called"
    (fake_bin / "sudo").write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    (fake_bin / "sudo").chmod(0o755)
    env = os.environ.copy()
    env.pop("CONDA_PREFIX", None)
    env["PATH"] = f"{fake_bin}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["bash", str(ROOT / "launch.sh"), "--no-camera-setup", "--help"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not marker.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need admin rights on Windows")
def test_oakd_bridge_uses_the_python_chosen_by_launch_sh(monkeypatch, tmp_path, capsys):
    launcher = _load_launcher(
        monkeypatch,
        tmp_path,
        "import sys, time\n"
        "print('OAKD_BRIDGE_READY python', sys.executable, flush=True)\n"
        "time.sleep(60)\n",
    )
    marker_python = tmp_path / "bridge-python"
    marker_python.symlink_to(sys.executable)
    monkeypatch.setenv("LELAB_OAKD_VIDEO_DEV", "/dev/video9")
    monkeypatch.setenv("LELAB_OAKD_PYTHON", str(marker_python))
    bridge = launcher.start_oakd_bridge()
    try:
        assert bridge is not None
        assert bridge.args[0] == str(marker_python)
    finally:
        launcher.stop_oakd_bridge(bridge)
