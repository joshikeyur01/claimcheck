# demo

The values below are illustrative. They exist to show each kind of binding.

On the 100<!-- claim: outputs/metrics.json:n_engines --> test engines the twin reaches an
RMSE of 17.37 with 62.5%<!-- claim: outputs/metrics.json:test.late_fraction scale=100 -->
of alerts late. The best model is GRU.

| model | RMSE | params |
|---|---|---|
| GRU | **15.49** | 41,217 |
| LSTM | 16.10 | 54,913 |
| Forest | 17.35 | 0 |

Worst-case p99 latency across seeds was 44.9 ms.
