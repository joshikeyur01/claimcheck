"""End-to-end behaviour of the checker, built around the failures it exists to catch."""

from __future__ import annotations

import json
from pathlib import Path
from textwrap import dedent

import pytest

from claimcheck.check import run
from claimcheck.compare import ERROR, WARN
from claimcheck.config import ConfigError, discover, parse


def project(tmp_path: Path, readme: str, artifacts: dict[str, object], claims: str = "") -> Path:
    (tmp_path / "README.md").write_text(dedent(readme))
    out = tmp_path / "outputs"
    out.mkdir()
    for name, data in artifacts.items():
        target = out / name
        target.write_text(data if isinstance(data, str) else json.dumps(data))
    if claims:
        (tmp_path / "claims.toml").write_text(dedent(claims))
    return tmp_path


def messages(report: object, severity: str) -> list[str]:
    return [f.message for f in report.findings if f.severity == severity]  # type: ignore[attr-defined]


# --------------------------------------------------------------------- markers


def test_marker_ok_and_drift(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        RMSE 17.37<!-- claim: outputs/m.json:rmse --> and PHM 600<!-- claim: outputs/m.json:phm -->.
        """,
        {"m.json": {"rmse": 17.371, "phm": 612.4}},
    )
    report = run(discover(root))
    assert report.compared == 2
    [drift] = report.errors
    assert drift.line == 2 and drift.expected == "612.4" and drift.actual == "600"


def test_marker_scale_and_tolerance(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        "62.5%<!-- claim: outputs/m.json:f scale=100 --> and 17<!-- claim: outputs/m.json:r tol=0.5 -->\n",
        {"m.json": {"f": 0.625, "r": 17.4}},
    )
    assert not run(discover(root)).findings


def test_marker_without_number_is_an_error(tmp_path: Path) -> None:
    root = project(tmp_path, "no number here <!-- claim: outputs/m.json:r -->\n", {"m.json": {"r": 1}})
    assert messages(run(discover(root)), ERROR) == ["marker has no number before it on its line"]


def test_markers_in_code_fences_are_examples_not_claims(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        ```markdown
        RMSE 99<!-- claim: outputs/m.json:r -->
        ```
        """,
        {"m.json": {"r": 1}},
    )
    assert run(discover(root)).claims == 0


def test_two_markers_on_one_line_bind_their_own_numbers(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        "a 1<!-- claim: outputs/m.json:a --> b 2<!-- claim: outputs/m.json:b -->\n",
        {"m.json": {"a": 1, "b": 2}},
    )
    report = run(discover(root))
    assert report.compared == 2 and not report.findings


def test_marker_inside_table_cell(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | model | RMSE |
        |---|---|
        | GRU | 15.49<!-- claim: outputs/m.json:gru --> |
        """,
        {"m.json": {"gru": 15.6}},
    )
    [drift] = run(discover(root)).errors
    assert drift.line == 4


# --------------------------------------------------------------------- prose


PROSE = """
[[claim]]
id = "rmse"
doc = "README.md"
pattern = "RMSE of {value}"
source = "outputs/m.json:rmse"
occurrences = 2
"""


def test_prose_survives_rewrapping(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        "The twin reaches an RMSE\nof 17.37 here, and an RMSE of 17.4 there.\n",
        {"m.json": {"rmse": 17.371}},
        PROSE,
    )
    report = run(discover(root))
    assert report.compared == 2 and not report.findings


def test_restatement_count_is_guarded(tmp_path: Path) -> None:
    root = project(tmp_path, "an RMSE of 17.37.\n", {"m.json": {"rmse": 17.371}}, PROSE)
    [warning] = run(discover(root)).warnings
    assert warning.expected == "2 occurrence(s)" and warning.actual == "1"


def test_pattern_that_matches_nothing_is_an_error(tmp_path: Path) -> None:
    root = project(tmp_path, "Root mean square error: 17.37\n", {"m.json": {"rmse": 17.371}}, PROSE)
    assert "unguarded" in messages(run(discover(root)), ERROR)[0]


def test_text_claim(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        "The best model is LSTM.\n",
        {"m.json": {"best": "GRU"}},
        """
        [[claim]]
        doc = "README.md"
        pattern = "best model is {value}\\\\."
        source = "outputs/m.json:best"
        text = true
        """,
    )
    [drift] = run(discover(root)).errors
    assert (drift.expected, drift.actual) == ("GRU", "LSTM")


# --------------------------------------------------------------------- tables


TABLE = """
[[table]]
id = "models"
doc = "README.md"
anchor = "params"
rows = "outputs/m.json:models"
key = "name"
[table.columns]
RMSE = "rmse"
params = "params"
"""

MODELS = {
    "models": [
        {"name": "GRU", "rmse": 15.494, "params": 41217},
        {"name": "LSTM", "rmse": 16.102, "params": 54913},
    ]
}


def test_table_ok(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        ## Results

        | model | RMSE \u2193 | params |
        |---|---:|---:|
        | **GRU** *(selected)* | 15.49 | 41,217 |
        | LSTM | 16.10 | 54,913 |
        """,
        {"m.json": MODELS},
        TABLE,
    )
    report = run(discover(root))
    assert report.compared == 4 and not report.findings


def test_table_cell_drift_stale_row_and_missing_row(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | model | RMSE | params |
        |---|---|---|
        | GRU | 15.80 | 41,217 |
        | CNN | 18.00 | 9,000 |
        """,
        {"m.json": MODELS},
        TABLE,
    )
    errors = run(discover(root)).errors
    found = {e.message for e in errors}
    assert "GRU / RMSE" in found
    assert "artifact row 'LSTM' is missing from the table" in found
    assert "table row 'CNN' has no artifact row (stale?)" in found


def test_incomplete_table_tolerates_extra_rows(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | model | RMSE | params |
        |---|---|---|
        | GRU | 15.49 | 41,217 |
        | CNN | 18.00 | 9,000 |
        """,
        {"m.json": {"models": [MODELS["models"][0]]}},
        TABLE.replace("[table.columns]", "complete = false\n[table.columns]"),
    )
    assert not run(discover(root)).findings


def test_ambiguous_anchor_is_an_error(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | model | params |
        |---|---|
        | GRU | 1 |

        | model | params |
        |---|---|
        | GRU | 1 |
        """,
        {"m.json": MODELS},
        TABLE,
    )
    [err] = run(discover(root)).errors
    assert "exactly one table" in err.message and err.actual == "2"


def test_explicit_cell_claim(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | fault | recall |
        |---|---|
        | friction | 0.00 |
        """,
        {"e.json": {"recall": {"friction": 0.0}}},
        """
        [[table]]
        doc = "README.md"
        anchor = "recall"
        [[table.cell]]
        row = "friction"
        column = "recall"
        source = "outputs/e.json:recall.friction"
        """,
    )
    report = run(discover(root))
    assert report.compared == 1 and not report.findings


# --------------------------------------------------------------------- coverage and artifacts


def test_unread_artifact_is_flagged_and_excuse_clears_it(tmp_path: Path) -> None:
    root = project(tmp_path, "nothing\n", {"a.json": {}, "b.json": {}})
    settings = parse({"artifacts": ["outputs/*.json"], "excused": {"outputs/b.json": "plots only"}}, root)
    [warning] = run(settings).warnings
    assert warning.doc == "outputs/a.json"


def test_stale_excuse_is_flagged(tmp_path: Path) -> None:
    root = project(tmp_path, "nothing\n", {})
    settings = parse({"excused": {"outputs/gone.json": "was a sweep"}}, root)
    assert run(settings).warnings[0].message == "excused artifact no longer exists"


def test_missing_artifact_skips_or_fails(tmp_path: Path) -> None:
    root = project(tmp_path, "RMSE 17<!-- claim: outputs/absent.json:r -->\n", {})
    lenient = run(discover(root))
    assert lenient.skipped and not lenient.errors
    strict = run(discover(root), require_artifacts=True)
    assert strict.errors[0].message == "artifact missing"


# --------------------------------------------------------------------- config


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        (
            {"claim": [{"doc": "R", "pattern": "x {value}", "source": "a.json:x", "occurences": 2}]},
            "unknown key",
        ),
        ({"claim": [{"doc": "R", "pattern": "no group", "source": "a.json:x"}]}, "needs \\{value\\}"),
        ({"table": [{"doc": "R", "anchor": "x", "rows": "a.json:r"}]}, "needs 'key'"),
        ({"table": [{"doc": "R", "anchor": "x"}]}, "give 'rows'"),
        ({"excused": {"a.json": ""}}, "non-empty reason"),
        (
            {
                "claim": [
                    {"id": "a", "doc": "R", "pattern": "{value}", "source": "a.json:x"},
                    {"id": "a", "doc": "R", "pattern": "{value}", "source": "a.json:y"},
                ]
            },
            "duplicate id",
        ),
    ],
)
def test_config_errors(tmp_path: Path, raw: dict[str, object], match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        parse(raw, tmp_path)


def test_key_written_after_columns_header_gets_a_clear_error(tmp_path: Path) -> None:
    raw = {
        "table": [
            {
                "doc": "R",
                "anchor": "x",
                "rows": "a.json:r",
                "key": "k",
                "columns": {"RMSE": "rmse", "complete": False},
            }
        ]
    }
    with pytest.raises(ConfigError, match="move 'complete' above"):
        parse(raw, tmp_path)


def test_pyproject_section_is_discovered(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.claimcheck]\ndocs = ["NOTES.md"]\n')
    assert discover(tmp_path).docs == ("NOTES.md",)


def test_warning_severity_for_last_digit(tmp_path: Path) -> None:
    root = project(tmp_path, "x 17.36<!-- claim: outputs/m.json:r -->\n", {"m.json": {"r": 17.3712}})
    assert [f.severity for f in run(discover(root)).findings] == [WARN]


def test_aliases_map_artifact_keys_to_doc_labels(tmp_path: Path) -> None:
    root = project(
        tmp_path,
        """
        | method | RMSE |
        |---|---|
        | Deep CNN, Babu et al. (2016) | 18.45 |
        """,
        {"p.json": {"rows": [{"label": "Deep CNN (Babu et al.)", "rmse": 18.45}]}},
        """
        [[table]]
        doc = "README.md"
        anchor = "RMSE"
        rows = "outputs/p.json:rows"
        key = "label"
        [table.aliases]
        "Deep CNN (Babu et al.)" = "Deep CNN, Babu et al."
        [table.columns]
        RMSE = "rmse"
        """,
    )
    report = run(discover(root))
    assert report.compared == 1 and not report.findings
