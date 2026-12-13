"""Run every claim against its artifact and collect findings.

Three kinds of binding, from lightest to most structured:

1. **Inline markers** in any scanned doc: ``17.37<!-- claim: outputs/m.json:test.rmse -->``.
   The marker binds the last number before it on the same line and renders invisibly.
2. **Prose claims** in the config: a regex with ``{value}`` and a source reference, plus how
   many times the claim is stated. A restatement added or dropped is itself a finding.
3. **Table claims**: an anchor that picks one table, a list of artifact rows, and a mapping
   from column headers to fields. Stale rows and undocumented rows are both findings.

Two self-checks keep the tool honest about itself: a claim that compared nothing is an
error (an anchor drifted, or a pattern stopped matching), and an artifact that no claim
read is a warning unless it is excused with a reason.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compare import ERROR, NUMBER, OK, WARN, compare_value, format_expected, numbers_in
from .config import CellClaim, Settings, TableClaim
from .markdown import Table, clean, flexible_space, line_of, parse_tables, strip_fences
from .sources import Artifacts, MissingArtifact, SourceError, walk

MARKER = re.compile(r"<!--\s*claim:?\s+(?P<body>.*?)\s*-->", re.S)
_MARKER_OPTS = {"scale", "tol", "tolerance"}


@dataclass(frozen=True)
class Finding:
    severity: str
    doc: str
    line: int
    claim: str
    message: str
    expected: str = ""
    actual: str = ""

    @property
    def location(self) -> str:
        return f"{self.doc}:{self.line}" if self.line else self.doc


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    compared: int = 0
    claims: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)
    artifacts_used: set[str] = field(default_factory=set)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARN]

    def failed(self, strict: bool) -> bool:
        return bool(self.errors) or (strict and bool(self.warnings))


class _Docs:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._text: dict[str, str | None] = {}
        self._tables: dict[str, list[Table]] = {}

    def text(self, doc: str) -> str | None:
        if doc not in self._text:
            path = self.root / doc
            self._text[doc] = path.read_text(encoding="utf-8") if path.is_file() else None
        return self._text[doc]

    def tables(self, doc: str) -> list[Table]:
        if doc not in self._tables:
            body = self.text(doc)
            self._tables[doc] = parse_tables(body) if body is not None else []
        return self._tables[doc]


def expand_globs(root: Path, patterns: tuple[str, ...]) -> list[str]:
    found: set[str] = set()
    for pattern in patterns:
        for path in root.glob(pattern):
            if path.is_file():
                found.add(path.relative_to(root).as_posix())
    return sorted(found)


def run(settings: Settings, *, require_artifacts: bool = False) -> Report:
    root = settings.root
    report = Report()
    art = Artifacts(root)
    docs = _Docs(root)

    def missing(claim_id: str, doc: str, exc: MissingArtifact) -> None:
        report.skipped.append((claim_id, exc.path))
        if require_artifacts:
            report.findings.append(Finding(ERROR, doc, 0, claim_id, "artifact missing", exc.path))

    for doc in expand_globs(root, settings.docs):
        _check_markers(doc, docs, art, report, missing)

    for claim in settings.prose:
        report.claims += 1
        body = docs.text(claim.doc)
        if body is None:
            report.findings.append(Finding(ERROR, claim.doc, 0, claim.id, "doc not found"))
            continue
        try:
            expected = art.resolve(claim.source, scale=claim.scale)
        except MissingArtifact as exc:
            missing(claim.id, claim.doc, exc)
            continue
        except SourceError as exc:
            report.findings.append(Finding(ERROR, claim.doc, 0, claim.id, f"source: {exc}"))
            continue
        _check_prose(claim, strip_fences(body), expected, report)

    for table in settings.tables:
        report.claims += 1
        if docs.text(table.doc) is None:
            report.findings.append(Finding(ERROR, table.doc, 0, table.id, "doc not found"))
            continue
        try:
            _check_table(table, docs.tables(table.doc), art, report)
        except MissingArtifact as exc:
            missing(table.id, table.doc, exc)
        except SourceError as exc:
            report.findings.append(Finding(ERROR, table.doc, 0, table.id, f"source: {exc}"))

    report.findings.extend(_coverage(settings, art))
    report.artifacts_used = set(art.used)
    report.findings.sort(key=lambda f: (f.severity != ERROR, f.doc, f.line, f.claim))
    return report


# --------------------------------------------------------------------------- markers


def _marker_options(body: str) -> tuple[str, dict[str, float]]:
    parts = shlex.split(body)
    if not parts:
        raise SourceError("empty claim marker")
    ref, opts = parts[0], {}
    for part in parts[1:]:
        key, sep, value = part.partition("=")
        if not sep or key not in _MARKER_OPTS:
            raise SourceError(f"unknown marker option {part!r}; use scale= or tol=")
        try:
            opts["tolerance" if key == "tol" else key] = float(value)
        except ValueError as exc:
            raise SourceError(f"marker option {part!r} is not a number") from exc
    return ref, opts


def _check_markers(doc: str, docs: _Docs, art: Artifacts, report: Report, missing: Any) -> None:
    body = docs.text(doc)
    if body is None:
        return
    body = strip_fences(body)
    for match in MARKER.finditer(body):
        line = line_of(body, match.start())
        claim_id = f"marker@{doc}:{line}"
        report.claims += 1
        line_start = body.rfind("\n", 0, match.start()) + 1
        prev = MARKER.search(body, line_start, match.start())
        while prev is not None:
            line_start = prev.end()
            prev = MARKER.search(body, line_start, match.start())
        literals = numbers_in(body[line_start : match.start()])
        if not literals:
            report.findings.append(
                Finding(ERROR, doc, line, claim_id, "marker has no number before it on its line")
            )
            continue
        try:
            ref, opts = _marker_options(match.group("body"))
            expected = art.resolve(ref, scale=opts.get("scale"))
        except MissingArtifact as exc:
            missing(claim_id, doc, exc)
            continue
        except SourceError as exc:
            report.findings.append(Finding(ERROR, doc, line, claim_id, f"source: {exc}"))
            continue
        severity, actual = compare_value(expected, literals[-1], tolerance=opts.get("tolerance"))
        report.compared += 1
        if severity != OK:
            report.findings.append(
                Finding(severity, doc, line, claim_id, ref, format_expected(expected), actual)
            )


# --------------------------------------------------------------------------- prose


def _check_prose(claim: Any, body: str, expected: Any, report: Report) -> None:
    matches = list(re.finditer(flexible_space(claim.pattern), body, re.I | re.M))
    if not matches:
        report.findings.append(
            Finding(ERROR, claim.doc, 0, claim.id, "pattern matched nothing — the claim is unguarded")
        )
        return
    if len(matches) != claim.occurrences:
        report.findings.append(
            Finding(
                WARN,
                claim.doc,
                line_of(body, matches[0].start()),
                claim.id,
                "claim stated a different number of times than declared",
                f"{claim.occurrences} occurrence(s)",
                str(len(matches)),
            )
        )
    for match in matches:
        shown = match.group("value")
        if claim.text:
            severity, actual = compare_value(str(expected), clean(shown))
        else:
            severity, actual = compare_value(expected, shown, tolerance=claim.tolerance)
        report.compared += 1
        if severity != OK:
            report.findings.append(
                Finding(
                    severity,
                    claim.doc,
                    line_of(body, match.start()),
                    claim.id,
                    " ".join(match.group(0).split())[:70],
                    format_expected(expected),
                    actual,
                )
            )


# --------------------------------------------------------------------------- tables


def _column_index(header: tuple[str, ...], spec: int | str) -> int | None:
    if isinstance(spec, int):
        return spec if 0 <= spec < len(header) else None
    rx = re.compile(spec, re.I)
    hits = [i for i, cell in enumerate(header) if rx.search(clean(cell))]
    return hits[0] if len(hits) == 1 else None


def _same_key(cell: str, key: Any) -> bool:
    shown = clean(cell)
    if isinstance(key, (int, float)) and not isinstance(key, bool):
        literals = numbers_in(shown)
        return bool(literals) and abs(float(literals[0].replace(",", "")) - float(key)) < 1e-9
    return shown.lower() == str(key).strip().lower()


def _check_table(spec: TableClaim, tables: list[Table], art: Artifacts, report: Report) -> None:
    def err(line: int, message: str, expected: str = "", actual: str = "") -> None:
        report.findings.append(Finding(ERROR, spec.doc, line, spec.id, message, expected, actual))

    rx = re.compile(spec.anchor, re.I)
    candidates = [t for t in tables if rx.search(t.context)]
    if len(candidates) != 1:
        err(0, f"anchor /{spec.anchor}/ must pick exactly one table", "1 table", str(len(candidates)))
        return
    table = candidates[0]
    key_col = _column_index(table.header, spec.key_column)
    if key_col is None:
        err(table.line, f"key column {spec.key_column!r} not found exactly once in header")
        return

    before = report.compared
    claimed_rows: set[int] = set()

    if spec.rows is not None:
        columns: dict[int, tuple[str, Any]] = {}
        for header_rx, column in spec.columns.items():
            idx = _column_index(table.header, header_rx)
            if idx is None:
                err(table.line, f"column /{header_rx}/ not found exactly once in header")
                return
            columns[idx] = (header_rx, column)
        rows = art.resolve(spec.rows)
        if not isinstance(rows, list):
            err(0, f"rows source must be a list, got {type(rows).__name__}")
            return
        for record in rows:
            key = walk(record, spec.key or "")
            key = spec.aliases.get(str(key), key)
            hits = [r for r in table.rows if key_col < len(r.cells) and _same_key(r.cells[key_col], key)]
            if not hits:
                if spec.complete:
                    err(table.line, f"artifact row {key!r} is missing from the table")
                continue
            if len(hits) > 1:
                err(hits[1].line, f"row {key!r} appears {len(hits)} times")
            row = hits[0]
            claimed_rows.add(row.line)
            for idx, (header_rx, column) in columns.items():
                expected = walk(record, column.path)
                if column.scale is not None:
                    expected = expected * column.scale
                cell = row.cells[idx] if idx < len(row.cells) else ""
                _grade_cell(spec, row.line, f"{key} / {header_rx}", expected, cell, column.tolerance, report)
        if spec.complete:
            for row in table.rows:
                if row.line not in claimed_rows:
                    shown = clean(row.cells[key_col]) if key_col < len(row.cells) else ""
                    err(row.line, f"table row {shown!r} has no artifact row (stale?)")

    for cell_claim in spec.cells:
        _check_cell(spec, cell_claim, table, key_col, art, report)

    if report.compared == before:
        err(table.line, "table claim compared nothing — the table is unguarded")


def _check_cell(
    spec: TableClaim, claim: CellClaim, table: Table, key_col: int, art: Artifacts, report: Report
) -> None:
    idx = _column_index(table.header, claim.column)
    rows = [r for r in table.rows if key_col < len(r.cells) and _same_key(r.cells[key_col], claim.row)]
    if idx is None or len(rows) != 1:
        report.findings.append(
            Finding(
                ERROR,
                spec.doc,
                table.line,
                spec.id,
                f"cell {claim.row!r} / /{claim.column}/ not found exactly once",
            )
        )
        return
    expected = art.resolve(claim.source, scale=claim.scale)
    cell = rows[0].cells[idx] if idx < len(rows[0].cells) else ""
    _grade_cell(spec, rows[0].line, f"{claim.row} / {claim.column}", expected, cell, claim.tolerance, report)


def _grade_cell(
    spec: TableClaim, line: int, what: str, expected: Any, cell: str, tolerance: float | None, report: Report
) -> None:
    shown = clean(cell)
    severity, actual = compare_value(expected, shown, tolerance=tolerance)
    report.compared += 1
    if severity != OK:
        report.findings.append(
            Finding(severity, spec.doc, line, spec.id, what, format_expected(expected), actual)
        )


# --------------------------------------------------------------------------- coverage


def _coverage(settings: Settings, art: Artifacts) -> list[Finding]:
    findings: list[Finding] = []
    present = expand_globs(settings.root, settings.artifacts)
    for path in present:
        if path not in art.used and path not in settings.excused:
            findings.append(
                Finding(WARN, path, 0, "coverage", "artifact is read by no claim — guard it or excuse it")
            )
    for path in settings.excused:
        if not (settings.root / path).exists():
            findings.append(Finding(WARN, path, 0, "coverage", "excused artifact no longer exists"))
    return findings


__all__ = ["NUMBER", "Finding", "Report", "run"]
