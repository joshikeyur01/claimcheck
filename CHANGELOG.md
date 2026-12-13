# Changelog

## 0.1.0 (unreleased)

First release, extracted from `twin-turbofan/src/validate_docs.py` and made declarative.

- Inline `<!-- claim: ... -->` markers, prose claims and table claims.
- Source selectors over JSON, CSV, TOML and YAML, with filters and reducers.
- Printed-precision comparison with an ok / warn / drift grade; exact match for counts.
- Self-checks: unmatched patterns, empty tables, ambiguous anchors, unread artifacts,
  stale excuses and unknown config keys.
- Text, GitHub-annotation and JSON output; composite GitHub Action; pre-commit hook.
