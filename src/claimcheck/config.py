"""Load claim definitions from ``claims.toml`` or ``[tool.claimcheck]`` in ``pyproject.toml``.

Unknown keys are errors, not warnings: a misspelt ``occurences`` that is silently ignored
would turn a guard off without anyone noticing.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compare import NUMBER

DEFAULT_DOCS = ["README.md", "docs/**/*.md"]


class ConfigError(Exception):
    """The claims file is malformed. Exit code 2, distinct from drift."""


@dataclass(frozen=True)
class Column:
    path: str
    scale: float | None = None
    tolerance: float | None = None


@dataclass(frozen=True)
class ProseClaim:
    id: str
    doc: str
    pattern: str
    source: str
    occurrences: int = 1
    scale: float | None = None
    tolerance: float | None = None
    text: bool = False


@dataclass(frozen=True)
class CellClaim:
    row: str
    column: str
    source: str
    scale: float | None = None
    tolerance: float | None = None


@dataclass(frozen=True)
class TableClaim:
    id: str
    doc: str
    anchor: str
    rows: str | None = None
    key: str | None = None
    key_column: int | str = 0
    columns: dict[str, Column] = field(default_factory=dict)
    cells: tuple[CellClaim, ...] = ()
    complete: bool = True
    aliases: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Settings:
    root: Path
    docs: tuple[str, ...] = tuple(DEFAULT_DOCS)
    artifacts: tuple[str, ...] = ()
    excused: dict[str, str] = field(default_factory=dict)
    prose: tuple[ProseClaim, ...] = ()
    tables: tuple[TableClaim, ...] = ()
    source: Path | None = None


def expand_pattern(pattern: str, *, text: bool = False) -> str:
    """``{value}`` becomes a named group matching one number (or one word run for text).

    Patterns may instead carry their own ``(?P<value>...)`` group.
    """
    group = r"(?P<value>[^\s|,;.]+(?: [^\s|,;.]+)*?)" if text else f"(?P<value>{NUMBER})"
    if "{value}" in pattern:
        return pattern.replace("{value}", group)
    if "(?P<value>" not in pattern:
        raise ConfigError(f"pattern needs {{value}} or a (?P<value>...) group: {pattern!r}")
    return pattern


def _take(table: dict[str, Any], allowed: set[str], where: str) -> dict[str, Any]:
    unknown = set(table) - allowed
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {sorted(unknown)}; allowed {sorted(allowed)}")
    return table


def _req(table: dict[str, Any], key: str, where: str) -> Any:
    if key not in table:
        raise ConfigError(f"{where}: missing required key {key!r}")
    return table[key]


def _opt_float(value: Any, where: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}: expected a number, got {value!r}")
    return float(value)


def _column(raw: Any, where: str) -> Column:
    if isinstance(raw, str):
        return Column(path=raw)
    if isinstance(raw, dict):
        _take(raw, {"path", "scale", "tolerance"}, where)
        return Column(
            path=_req(raw, "path", where),
            scale=_opt_float(raw.get("scale"), where),
            tolerance=_opt_float(raw.get("tolerance"), where),
        )
    raise ConfigError(f"{where}: a column is a field path or {{path=, scale=, tolerance=}}")


def parse(raw: dict[str, Any], root: Path, source: Path | None = None) -> Settings:
    _take(raw, {"docs", "artifacts", "excused", "claim", "table"}, "claimcheck")
    ids: set[str] = set()

    def unique(claim_id: str, where: str) -> str:
        if claim_id in ids:
            raise ConfigError(f"{where}: duplicate id {claim_id!r}")
        ids.add(claim_id)
        return claim_id

    prose: list[ProseClaim] = []
    for n, item in enumerate(raw.get("claim", []), 1):
        where = f"claim #{n}"
        _take(
            item,
            {"id", "doc", "pattern", "source", "occurrences", "scale", "tolerance", "text"},
            where,
        )
        is_text = bool(item.get("text", False))
        pattern = expand_pattern(_req(item, "pattern", where), text=is_text)
        prose.append(
            ProseClaim(
                id=unique(item.get("id", f"claim-{n}"), where),
                doc=_req(item, "doc", where),
                pattern=pattern,
                source=_req(item, "source", where),
                occurrences=int(item.get("occurrences", 1)),
                scale=_opt_float(item.get("scale"), where),
                tolerance=_opt_float(item.get("tolerance"), where),
                text=is_text,
            )
        )

    tables: list[TableClaim] = []
    for n, item in enumerate(raw.get("table", []), 1):
        where = f"table #{n}"
        _take(
            item,
            {"id", "doc", "anchor", "rows", "key", "key_column", "columns", "cell", "complete", "aliases"},
            where,
        )
        cells = tuple(
            CellClaim(
                row=str(_req(c, "row", f"{where} cell #{i}")),
                column=_req(c, "column", f"{where} cell #{i}"),
                source=_req(c, "source", f"{where} cell #{i}"),
                scale=_opt_float(c.get("scale"), where),
                tolerance=_opt_float(c.get("tolerance"), where),
            )
            for i, c in enumerate(item.get("cell", []), 1)
            if _take(c, {"row", "column", "source", "scale", "tolerance"}, f"{where} cell #{i}")
        )
        rows = item.get("rows")
        if rows is not None and "key" not in item:
            raise ConfigError(f"{where}: 'rows' needs 'key', the field naming each row")
        if rows is None and not cells:
            raise ConfigError(f"{where}: give 'rows' + 'columns', or at least one [[table.cell]]")
        raw_columns = item.get("columns", {})
        misplaced_keys = {"complete", "key_column", "key", "rows", "anchor", "doc", "id", "aliases"}
        for misplaced in misplaced_keys & set(raw_columns):
            raise ConfigError(
                f"{where}: {misplaced!r} ended up inside [table.columns]; in TOML, keys written "
                f"after a [section] header belong to it, so move {misplaced!r} above [table.columns]"
            )
        columns = {h: _column(v, f"{where} column {h!r}") for h, v in raw_columns.items()}
        if rows is not None and not columns:
            raise ConfigError(f"{where}: 'rows' needs at least one entry in [table.columns]")
        tables.append(
            TableClaim(
                id=unique(item.get("id", f"table-{n}"), where),
                doc=_req(item, "doc", where),
                anchor=_req(item, "anchor", where),
                rows=rows,
                key=item.get("key"),
                key_column=item.get("key_column", 0),
                columns=columns,
                cells=cells,
                complete=bool(item.get("complete", True)),
                aliases={str(k): str(v) for k, v in item.get("aliases", {}).items()},
            )
        )

    excused = raw.get("excused", {})
    if not all(isinstance(v, str) and v.strip() for v in excused.values()):
        raise ConfigError("excused: every entry needs a non-empty reason")

    return Settings(
        root=root,
        docs=tuple(raw.get("docs", DEFAULT_DOCS)),
        artifacts=tuple(raw.get("artifacts", ())),
        excused=dict(excused),
        prose=tuple(prose),
        tables=tuple(tables),
        source=source,
    )


def discover(root: Path, explicit: Path | None = None) -> Settings:
    """``--config`` if given, else ``claims.toml``, else ``[tool.claimcheck]``, else defaults."""
    if explicit is not None:
        if not explicit.is_file():
            raise ConfigError(f"config file not found: {explicit}")
        return _from_file(explicit, root)
    claims = root / "claims.toml"
    if claims.is_file():
        return _from_file(claims, root)
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = _read_toml(pyproject)
        section = data.get("tool", {}).get("claimcheck")
        if section is not None:
            return parse(section, root, pyproject)
    return Settings(root=root)


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name}: {exc}") from exc


def _from_file(path: Path, root: Path) -> Settings:
    data = _read_toml(path)
    if path.name == "pyproject.toml":
        data = data.get("tool", {}).get("claimcheck", {})
    return parse(data, root, path)
