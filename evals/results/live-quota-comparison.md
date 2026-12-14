# AX live provider quota run

Baseline `8937fbc2031b` and after `ad3099501ffd` used the same 32 cases and six workers.

| Metric | Baseline | After |
| --- | --- | --- |
| Task success | 0/32 | 0/32 |
| Exact tool check | 0/32 | 4/32 |
| Valid schema checks | 3/3 | No observations |
| Attempt p50 (ms) | 40455.030458 | 2004.504 |
| Attempt p95 (ms) | 84091.611459 | 2209.01225 |
| Runs with estimated provider cost | 0 | 0 |
| Estimated USD per run | Unavailable | Unavailable |

Gemini returned HTTP 429 and named a Free-tier daily limit of 20 generation requests per project for gemini-3.6-flash. The initial serial warmup used part of that quota before the controlled run. All 32 baseline cases terminated with ResourceExhausted. All 32 after cases recorded a stopped state. The four after tool matches had an expected empty tool sequence. These durations measure failed attempts or graceful stops. No completed task was available for a successful-task latency or cost comparison.
