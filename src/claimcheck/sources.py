"""Resolve a source reference to a value inside an artifact file.

A reference is ``<file>:<path>``. The file is read according to its extension
(``.json``, ``.csv``, ``.toml``; ``.yaml``/``.yml`` when PyYAML is installed). The path
walks into it:

======================  ==================================================
``test.rmse``           key ``test``, then key ``rmse``
``models[0].rmse``      index into a list
``models[name=gru]``    the single list element whose ``name`` equals ``gru``
``["a.b"].c``           a key that itself contains dots
``models[*].rmse``      map over every element of a list
``...|mean``            reduce: ``mean min max sum len median first last``
======================  ==================================================

CSV files load as a list of row dicts, with numeric-looking cells converted, so
``runs.csv:[seed=42].p99_ms`` and ``runs.csv:[*].p99_ms|max`` both work.
"""

from __future__ import annotations

import csv
import json
import re
import statistics
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any


class SourceError(Exception):
    """A reference that cannot be resolved (bad path, missing key, ambiguous filter)."""


class MissingArtifact(SourceError):
    def __init__(self, path: str) -> None:
        super().__init__(f"artifact not found: {path}")
        self.path = path


_REDUCERS: dict[str, Callable[[list[Any]], Any]] = {
    "mean": lambda xs: statistics.fmean(xs),
    "median": lambda xs: statistics.median(xs),
    "min": min,
    "max": max,
    "sum": sum,
    "len": len,
    "first": lambda xs: xs[0],
    "last": lambda xs: xs[-1],
}


def split_ref(ref: str) -> tuple[str, str]:
    """``outputs/m.json:test.rmse`` -> (``outputs/m.json``, ``test.rmse``).

    The split is on the first ``:`` after the file extension, so Windows drive letters
    and paths with colons in the selector both behave.
    """
    match = re.match(r"^(?P<file>.+?\.(?:json|csv|toml|ya?ml))(?::(?P<path>.*))?$", ref.strip())
    if not match:
        raise SourceError(f"reference must look like <file.json|csv|toml|yaml>:<path>, got {ref!r}")
    return match.group("file"), match.group("path") or ""


def _coerce(cell: str) -> Any:
    text = cell.strip()
    if re.fullmatch(r"[-+]?\d+", text):
        return int(text)
    try:
        return float(text)
    except ValueError:
        return text


def load(path: Path) -> Any:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    if suffix == ".csv":
        with path.open(newline="", encoding="utf-8") as fh:
            return [{k: _coerce(v) for k, v in row.items()} for row in csv.DictReader(fh)]
    if suffix == ".toml":
        return tomllib.loads(path.read_text(encoding="utf-8"))
    if suffix in {".yaml", ".yml"}:
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise SourceError("YAML artifacts need PyYAML: pip install claimcheck[yaml]") from exc
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    raise SourceError(f"unsupported artifact type: {path.name}")


_TOKEN = re.compile(
    r"""
    \.?(?P<key>[A-Za-z_][\w\-]*)              # bare key
  | \[\s*"(?P<qkey>[^"]+)"\s*\]               # ["quoted.key"]
  | \[\s*(?P<index>-?\d+)\s*\]                # [3]
  | \[\s*(?P<star>\*)\s*\]                    # [*]
  | \[\s*(?P<fkey>[\w\-.]+)\s*=\s*(?P<fval>[^\]]+?)\s*\]   # [name=gru]
    """,
    re.VERBOSE,
)


def _matches(value: Any, wanted: str) -> bool:
    wanted = wanted.strip().strip('"')
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return abs(float(value) - float(wanted)) < 1e-12
        except ValueError:
            return False
    return str(value).lower() == wanted.lower()


def walk(data: Any, path: str) -> Any:
    """Apply a selector path (see module docstring) to already-loaded data."""
    selector, _, reducer = path.partition("|")
    selector = selector.strip()
    reducer = reducer.strip()
    current: Any = data
    mapped = False
    pos = 0
    while pos < len(selector):
        token = _TOKEN.match(selector, pos)
        if not token or token.end() == pos:
            raise SourceError(f"cannot parse selector at {selector[pos:]!r} in {path!r}")
        pos = token.end()
        step = _step_fn(token)
        if step is None:  # [*]
            if not isinstance(current, list):
                raise SourceError(f"[*] needs a list, found {type(current).__name__}")
            mapped = True
            continue
        current = [step(item) for item in current] if mapped else step(current)
    if reducer:
        if reducer not in _REDUCERS:
            raise SourceError(f"unknown reducer {reducer!r}; use one of {sorted(_REDUCERS)}")
        if not isinstance(current, list) or not current:
            raise SourceError(f"reducer {reducer!r} needs a non-empty list")
        current = _REDUCERS[reducer](current)
    elif mapped:
        raise SourceError(f"{path!r} selects many values; add a reducer such as |mean")
    return current


def _step_fn(token: re.Match[str]) -> Callable[[Any], Any] | None:
    if token.group("star"):
        return None
    key = token.group("key") or token.group("qkey")
    if key is not None:

        def by_key(node: Any) -> Any:
            if not isinstance(node, dict) or key not in node:
                raise SourceError(f"no key {key!r}")
            return node[key]

        return by_key
    if token.group("index") is not None:
        index = int(token.group("index"))

        def by_index(node: Any) -> Any:
            if not isinstance(node, list):
                raise SourceError(f"[{index}] needs a list, found {type(node).__name__}")
            try:
                return node[index]
            except IndexError as exc:
                raise SourceError(f"index {index} out of range ({len(node)} items)") from exc

        return by_index
    fkey, fval = token.group("fkey"), token.group("fval")

    def by_filter(node: Any) -> Any:
        if not isinstance(node, list):
            raise SourceError(f"[{fkey}={fval}] needs a list")
        hits = [x for x in node if isinstance(x, dict) and fkey in x and _matches(x[fkey], fval)]
        if len(hits) != 1:
            raise SourceError(f"[{fkey}={fval}] matched {len(hits)} items, need exactly 1")
        return hits[0]

    return by_filter


class Artifacts:
    """Reads artifacts relative to a root and records which files were consulted.

    The record of use is what the coverage audit runs on: an artifact that no claim ever
    opened is either unguarded or needs an excuse.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.used: set[str] = set()
        self._cache: dict[str, Any] = {}

    def data(self, file: str) -> Any:
        rel = Path(file).as_posix()
        self.used.add(rel)
        if rel not in self._cache:
            path = self.root / rel
            if not path.is_file():
                raise MissingArtifact(rel)
            self._cache[rel] = load(path)
        return self._cache[rel]

    def resolve(self, ref: str, *, scale: float | None = None) -> Any:
        file, path = split_ref(ref)
        value = walk(self.data(file), path)
        if scale is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SourceError(f"scale needs a number, {ref!r} is {type(value).__name__}")
            value = value * scale
        return value
