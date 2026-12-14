# AX live Gemini 3.5 Flash-Lite comparison

Baseline `8937fbc2031b` and after `d740c12ac65c` attempted the same 32 synthetic tasks in six workers per phase. Both used `gemini-3.5-flash-lite`, disabled model fallback, and spaced generation requests 4.25 seconds apart against the verified project quota of 15 requests per minute and 500 per day.

| Metric | Baseline | After |
| --- | --- | --- |
| Task success | 31/32 | 31/32 |
| Exact tool-call match | 23/32 | 23/32 |
| Valid schema checks | 209/209 | 208/208 |
| Wall time p50 (ms) | 178415.833209 | 178363.811625 |
| Wall time p95 (ms) | 229942.977167 | 230197.12525 |
| Latency excluding pacing p50 (ms) | 6313.152998 | 6167.188584 |
| Latency excluding pacing p95 (ms) | 7776.604874 | 8156.465959 |
| Generation attempts | 209 | 208 |
| Metered responses | 209 | 208 |
| Responses without token usage | 0 | 0 |
| Prompt tokens | 122697 | 123265 |
| Output tokens including thinking | 15480 | 15723 |
| Cached prompt tokens | 0 | 0 |
| Provider call exceptions | 0 | 0 |
| Free-tier generation charge (USD, total) | 0 | 0 |
| Paid-rate generation reference (USD, total) | 0.0755091 | 0.076287 |
| Paid-rate generation reference (USD, mean per case) | 0.002359659375 | 0.00238396875 |

Task success requires the expected workflow state and fields. Latency covers all attempts and uses nearest-rank percentiles. Wall time includes the shared quota pacer. The adjusted metric subtracts the per-case time spent in that pacer, including time waiting for its lock. Other time, including retrieval, execution and any application retries, remains in both measurements.

Google's Gemini API Free tier lists input and output at zero charge for this model. The paid-rate reference multiplies measured token totals by the standard undiscounted text rates of $0.30 per million input tokens and $2.50 per million output tokens, including thinking. The reference covers generation only and excludes embedding and infrastructure costs. [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

- [Baseline per-case results](2026-12-14-8937fbc2031b-baseline-live-gemini-3.5-flash-lite.json)
- [After per-case results](2026-12-14-d740c12ac65c-after-live-gemini-3.5-flash-lite.json)
