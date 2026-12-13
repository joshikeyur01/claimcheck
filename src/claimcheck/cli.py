"""``claimcheck`` command line.

Exit codes: 0 docs agree with artifacts, 1 drift, 2 configuration error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from pathlib import Path

from . import __version__
from .check import Report, run
from .config import ConfigError, discover


def render_text(report: Report, strict: bool, verbose: bool) -> Iterator[str]:
    if report.errors:
        yield "DRIFT: docs disagree with artifacts"
        for f in report.errors:
            yield f"  {f.location}  [{f.claim}] {f.message}"
            if f.expected or f.actual:
                yield f"      expected {f.expected}   doc says {f.actual}"
        yield ""
    if report.warnings:
        yield "warnings"
        for f in report.warnings:
            detail = f" (expected {f.expected}, doc says {f.actual})" if f.expected or f.actual else ""
            yield f"  {f.location}  [{f.claim}] {f.message}{detail}"
        yield ""
    if report.skipped:
        absent = sorted({path for _, path in report.skipped})
        yield f"skipped {len(report.skipped)} claim(s): missing artifacts {', '.join(absent)}"
        yield ""
    if verbose:
        yield f"artifacts read: {', '.join(sorted(report.artifacts_used)) or '(none)'}"
    summary = (
        f"{report.compared} numbers compared across {report.claims} claims, "
        f"{len(report.errors)} drift, {len(report.warnings)} warnings"
    )
    if report.skipped:
        summary += f", {len(report.skipped)} skipped"
    yield ("FAIL: " if report.failed(strict) else "OK: ") + summary


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def render_github(report: Report, strict: bool) -> Iterator[str]:
    """GitHub Actions workflow commands: each finding becomes an inline annotation."""
    for f in report.findings:
        level = "error" if f.severity == "error" or strict else "warning"
        detail = f" expected {f.expected}, doc says {f.actual}" if f.expected or f.actual else ""
        props = f"file={f.doc}" + (f",line={f.line}" if f.line else "") + f",title=claimcheck {f.claim}"
        yield f"::{level} {props}::{_escape(f.message + detail)}"
    yield from render_text(report, strict, verbose=False)


def render_json(report: Report, strict: bool) -> str:
    return json.dumps(
        {
            "ok": not report.failed(strict),
            "compared": report.compared,
            "claims": report.claims,
            "skipped": [{"claim": c, "artifact": a} for c, a in report.skipped],
            "findings": [f.__dict__ for f in report.findings],
            "artifacts_used": sorted(report.artifacts_used),
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="claimcheck",
        description="Fail the build when a number in your docs no longer matches the artifact it came from.",
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: cwd)")
    parser.add_argument("--config", type=Path, help="claims file (default: claims.toml, then pyproject.toml)")
    parser.add_argument("--strict", action="store_true", help="warnings fail the run too")
    parser.add_argument(
        "--require-artifacts",
        action="store_true",
        help="a missing artifact is an error instead of a skipped claim",
    )
    parser.add_argument("--format", choices=["text", "github", "json"], default="text")
    parser.add_argument("-v", "--verbose", action="store_true", help="list the artifacts read")
    parser.add_argument("--version", action="version", version=f"claimcheck {__version__}")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    try:
        settings = discover(root, args.config.resolve() if args.config else None)
        report = run(settings, require_artifacts=args.require_artifacts)
    except ConfigError as exc:
        print(f"claimcheck: config error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(render_json(report, args.strict))
    elif args.format == "github":
        for line in render_github(report, args.strict):
            print(line)
    else:
        for line in render_text(report, args.strict, args.verbose):
            print(line)
    return 1 if report.failed(args.strict) else 0
