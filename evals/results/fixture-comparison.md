# AX fixture before and after

Baseline `8937fbc2031b`. After `afb314843714`. Same questions and controlled provider faults in both runs.

| Metric | Baseline | After |
| --- | --- | --- |
| Task success | 29/32 | 32/32 |
| Exact tool match | 29/32 | 32/32 |
| Schema valid | 177/181 | 200/200 |
| Latency p50 (ms) | 25.956041 | 25.67225 |
| Latency p95 (ms) | 20085.617041 | 580.578917 |
| Estimated USD per run | Unavailable | Unavailable |

The timing includes actual retry sleeps for scripted 429 and 503 faults. Model inference, live provider accuracy, and billable cost remain unmeasured in this lane.
