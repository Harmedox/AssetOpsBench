"""Offline check of the Harbor tasks for the run 430059 sensor drift case (#709)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "harbor" / "sensor_drift_430059"
BUNDLE = Path(__file__).resolve().parents[1] / "sensor_drift_430059"


def test_harbor_tasks_pass_offline_check() -> None:
    result = subprocess.run(
        [sys.executable, "-I", str(PACKAGE / "build_tasks.py"), "check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.rstrip().endswith("PASS")


def test_lp_crosscheck_recovers_the_labels() -> None:
    pytest.importorskip("scipy")
    result = subprocess.run(
        [sys.executable, "-I", str(PACKAGE / "lp_crosscheck.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.rstrip().endswith("LP CROSS-CHECK PASS")


def test_certify_with_the_in_repo_bundle() -> None:
    if not (BUNDLE / "check_430059.py").is_file():
        pytest.skip("needs the #709 bundle under src/benchmark/sensor_drift_430059")
    result = subprocess.run(
        [sys.executable, "-I", str(PACKAGE / "build_tasks.py"), "certify"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.rstrip().endswith("CERTIFIED")
