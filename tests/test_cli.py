from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from claimcheck.cli import main

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"


@pytest.fixture
def demo(tmp_path: Path) -> Path:
    target = tmp_path / "demo"
    shutil.copytree(DEMO, target)
    return target


def test_demo_passes(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--root", str(demo), "--strict"]) == 0
    out = capsys.readouterr().out
    assert out.strip().endswith("OK: 11 numbers compared across 6 claims, 0 drift, 0 warnings")


def test_drift_exits_1_with_location(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    metrics = demo / "outputs" / "metrics.json"
    data = json.loads(metrics.read_text())
    data["test"]["rmse"] = 16.9  # a re-run changed the number; the README did not
    metrics.write_text(json.dumps(data))
    assert main(["--root", str(demo)]) == 1
    out = capsys.readouterr().out
    assert "README.md:6  [headline-rmse]" in out
    assert "expected 16.9   doc says 17.37" in out


def test_github_annotations(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (demo / "outputs" / "extra.json").write_text("{}")
    assert main(["--root", str(demo), "--format", "github"]) == 0
    assert main(["--root", str(demo), "--format", "github", "--strict"]) == 1
    out = capsys.readouterr().out
    assert "::warning file=outputs/extra.json,title=claimcheck coverage::" in out
    assert "::error file=outputs/extra.json,title=claimcheck coverage::" in out


def test_json_output(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--root", str(demo), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and payload["compared"] == 11


def test_config_error_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "claims.toml").write_text('[[claim]]\ndoc = "README.md"\n')
    assert main(["--root", str(tmp_path)]) == 2
    assert "config error" in capsys.readouterr().err
