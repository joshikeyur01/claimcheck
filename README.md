# claimcheck

Fail the build when a number in your docs no longer matches the artifact it came from.

Benchmarks get re-run, a selection rule changes, a model gains parameters, and the README
keeps quoting the old number. Nothing crashes and the tables still look authoritative. The
drift is found by whoever re-derives a number by hand, usually a reviewer or an
interviewer. `claimcheck` re-derives every bound number on every commit.

```text
DRIFT: docs disagree with artifacts
  README.md:145  [replay-rmse] (RMSE 17.371, alert
      expected 17.52   doc says 17.371
  README.md:271  [baseline-rmse] baseline improved to **17.371
      expected 17.52   doc says 17.371
  README.md:425  [published-fd001] artifact row 'MODBNE' is missing from the table
  README.md:432  [published-fd001] AGCNN / PHM/engine
      expected 2.255   doc says 2.31

FAIL: 18 numbers compared across 5 claims, 4 drift, 0 warnings
```

That run is the [`twin-turbofan`](examples/twin-turbofan.claims.toml) README after three
edits: the baseline RMSE in `outputs/metrics.json` changed, a table row was deleted, and a
cell was retyped.

No dependencies beyond the standard library. Python 3.11+.

## Three ways to bind a number

**1. Inline marker**, right after the number. HTML comments do not render on GitHub, so
readers never see it:

```markdown
The twin reaches an RMSE of 17.37<!-- claim: outputs/metrics.json:test.rmse --> on FD001,
with 62.5%<!-- claim: outputs/metrics.json:test.late_fraction scale=100 --> of alerts late.
```

The marker binds the last number before it on the same line. Options: `scale=` (for
percentages) and `tol=` (an absolute tolerance instead of printed precision).

**2. Prose claim** in `claims.toml`, for docs you would rather not annotate. The pattern
matches across line wraps, and `occurrences` counts restatements, so a copy of the claim
added elsewhere without a guard is flagged:

```toml
[[claim]]
id = "headline-rmse"
doc = "README.md"
pattern = "RMSE of {value}"
source = "outputs/metrics.json:test.rmse"
occurrences = 2
```

Set `text = true` to compare a word instead of a number (`best model is {value}\\.`).

**3. Table claim**: an anchor that picks exactly one table, a list of artifact rows, and
which header maps to which field. Cells are compared, and so are the rows themselves: an
artifact row missing from the table is drift, and so is a table row with no artifact row
behind it.

```toml
[[table]]
id = "models"
doc = "README.md"
anchor = "params"                      # regex over heading, prose above, header
rows = "outputs/models.json:models"
key = "name"
complete = true                        # keys go above [table.columns]
[table.aliases]
"Deep CNN (Babu et al.)" = "Deep CNN, Babu et al."
[table.columns]
"RMSE" = "rmse"
"params" = { path = "n_params", tolerance = 0 }
```

Single cells can be bound with `[[table.cell]]` (`row`, `column`, `source`).

## Source references

`<file>:<selector>`, where the file is `.json`, `.csv`, `.toml` or `.yaml` (with
`pip install claimcheck[yaml]`).

| selector | meaning |
|---|---|
| `test.rmse` | nested keys |
| `models[0]`, `models[-1]` | list index |
| `models[name=gru]` | the one element whose field matches; zero or several is an error |
| `["a.b"]` | a key containing dots |
| `models[*].rmse\|mean` | map, then reduce: `mean median min max sum len first last` |

CSV files load as a list of rows, so `runs.csv:[*].p99_ms|max` works.

## How numbers are compared

The precision the doc prints is the claim. `17.37` asserts the value to ±0.005.

| doc shows | artifact holds | result |
|---|---|---|
| `17.37` | 17.3712 | ok |
| `17.36` | 17.3712 | warn: one unit off in the last digit, usually a rounding path |
| `17.35` | 17.3712 | drift |
| `8,070` | 8070 | ok: thousands separators and typographic minus signs are understood |
| `101` | 100 (an integer) | drift: counts match exactly |

Warnings fail the run only with `--strict`.

## It checks itself

A guard that silently checks nothing is worse than no guard. So:

- a prose pattern that matches nothing, or a table claim that compared no cells, is drift;
- a table anchor that matches zero or several tables is drift;
- every file matched by `artifacts = [...]` that no claim reads is a warning, unless it is
  listed under `[excused]` with a reason; an excuse for a file that no longer exists is a
  warning too;
- a misspelt config key is an error (exit 2), not a silently ignored guard.

A claim whose artifact is missing is skipped and reported. Use `--require-artifacts` in CI
when the artifacts are committed or regenerated before the check.

## Running it

```bash
pip install claimcheck
claimcheck                       # claims.toml, else [tool.claimcheck] in pyproject.toml
claimcheck --strict -v           # warnings fail too; list artifacts read
claimcheck --format github       # inline annotations on the pull request
claimcheck --format json
```

Exit codes: `0` agree, `1` drift, `2` configuration error. Without a config, it scans
`README.md` and `docs/**/*.md` for markers.

**GitHub Action**

```yaml
- uses: joshikeyur01/claimcheck@v0
  with:
    args: --strict --require-artifacts
```

**pre-commit**

```yaml
- repo: https://github.com/joshikeyur01/claimcheck
  rev: v0.1.0
  hooks:
    - id: claimcheck
```

## Origin and limits

Extracted from the documentation validator in
[`twin-turbofan`](https://github.com/joshikeyur01/twin-turbofan), where real NASA C-MAPSS
results overturned earlier synthetic-data conclusions and every README figure had to be
re-derived. [`examples/twin-turbofan.claims.toml`](examples/twin-turbofan.claims.toml)
guards that repository's headline numbers and its comparison against published FD001
results.

Not handled: numbers inside images, numbers computed in prose ("a 20% improvement")
unless the artifact stores the derived value, and HTML tables.

## Licence

Apache-2.0.
