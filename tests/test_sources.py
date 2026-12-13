import json
from pathlib import Path

import pytest

from claimcheck.sources import Artifacts, MissingArtifact, SourceError, split_ref, walk

DATA = {
    "test": {"rmse": 17.37, "a.b": 3},
    "models": [
        {"name": "GRU", "rmse": 15.5, "seed": 42},
        {"name": "LSTM", "rmse": 16.1, "seed": 7},
    ],
}


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("test.rmse", 17.37),
        ('test["a.b"]', 3),
        ("models[0].name", "GRU"),
        ("models[-1].name", "LSTM"),
        ("models[name=lstm].rmse", 16.1),
        ("models[seed=42].name", "GRU"),
        ("models[*].rmse|max", 16.1),
        ("models[*].rmse|len", 2),
        ("models[*].rmse|mean", pytest.approx(15.8)),
    ],
)
def test_walk(path: str, value: object) -> None:
    assert walk(DATA, path) == value


@pytest.mark.parametrize(
    "path",
    ["nope", "models[9]", "models[name=XGB]", "models[*].rmse", "test.rmse|max", "models[*].rmse|avg"],
)
def test_walk_errors(path: str) -> None:
    with pytest.raises(SourceError):
        walk(DATA, path)


def test_ambiguous_filter_is_an_error() -> None:
    with pytest.raises(SourceError, match="matched 2"):
        walk({"x": [{"k": 1}, {"k": 1}]}, "x[k=1]")


def test_split_ref() -> None:
    assert split_ref("outputs/m.json:test.rmse") == ("outputs/m.json", "test.rmse")
    assert split_ref("runs.csv:[*].p|max") == ("runs.csv", "[*].p|max")
    with pytest.raises(SourceError):
        split_ref("outputs/m.txt:x")


def test_artifacts_record_use_and_scale(tmp_path: Path) -> None:
    (tmp_path / "m.json").write_text(json.dumps({"frac": 0.625}))
    (tmp_path / "r.csv").write_text("seed,p\n1,2.5\n2,4\n")
    art = Artifacts(tmp_path)
    assert art.resolve("m.json:frac", scale=100) == pytest.approx(62.5)
    assert art.resolve("r.csv:[seed=2].p") == 4
    assert art.used == {"m.json", "r.csv"}
    with pytest.raises(MissingArtifact):
        art.resolve("absent.json:x")
    with pytest.raises(SourceError, match="scale needs a number"):
        (tmp_path / "s.json").write_text('{"s": "GRU"}')
        art.resolve("s.json:s", scale=2)


def test_toml_artifact(tmp_path: Path) -> None:
    (tmp_path / "a.toml").write_text("[run]\nseconds = 60.016\n")
    assert Artifacts(tmp_path).resolve("a.toml:run.seconds") == 60.016
