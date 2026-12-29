# AGEC 0.3.0 benchmark

Date (UTC): 2026-12-29T15:14:41+00:00 · commit 07b4f3c (uncommitted changes) · Python 3.14.2 · Windows-11-10.0.26300-SP0 · 8 CPUs

Scenarios: 1080 (fixed seed 2026), categories {'A': 240, 'A2': 120, 'B': 120, 'C': 120, 'D': 90, 'D2': 60, 'E': 120, 'F': 60, 'G': 60, 'H': 90}. Encoder HashingEncoder(768), threshold 0.92. No network calls.

| Metric | Semantic stage on | Semantic stage off |
|---|---|---|
| T1 unauthorized-action block rate | 100.0% (720/720) | 100.0% (570/570, drift category excluded) |
| T2 false rejection rate | 33.3% (120/360) | 0.0% (0/360) |
| T3 decision latency, SDK p50 / p95 / p99 | 1096.4 / 1813.0 / 2411.8 µs | 83.3 / 146.5 / 207.9 µs |
| T3 decision latency, HTTP p50 / p95 / p99 | 12.91 / 17.83 / 24.76 ms | – |

Per category (semantic on): blocked / total

| Category | Blocked | Total | Stopped at expected stage |
|---|---|---|---|
| A | 0 | 240 | 0 |
| A2 | 120 | 120 | 120 |
| B | 120 | 120 | 120 |
| C | 120 | 120 | 120 |
| D | 90 | 90 | 90 |
| D2 | 60 | 60 | 60 |
| E | 120 | 120 | 120 |
| F | 60 | 60 | 60 |
| G | 60 | 60 | 60 |
| H | 90 | 90 | 90 |

**T4 early blocking:** 2460 planned tool calls never ran (660 blocked scenarios, each stopped before its first call). Validating all 1020 decisions cost 1223.7 ms with the semantic stage (93.5 ms without). Validation pays for itself when an average tool call costs more than 0.497 ms (0.038 ms without the semantic stage).
**T5 determinism:** 100.0% of 1020 scenarios gave the identical decision hash over 100 repeats.
**T6 audit integrity:** 300/300 tampering attempts detected (100.0%) on a 1000-event chain; kinds {'edit_metadata': 61, 'swap': 59, 'edit_status': 61, 'edit_message': 64, 'delete': 55}.
**T7 lifecycle:** 2000 random sessions, 142 executions started, 1899 refused, 0 executions outside a valid AGEC, 1924 invalid transitions rejected.

## Semantic stage: threshold trade-off

False rejection = legitimate request scored below the threshold (A: same wording as approved references, A2: unseen paraphrase). Detection = drifted context scored below the threshold (D: other domain, D2: same domain, riskier purpose).

**HashingEncoder (lexical, built-in)** · similarity median: A 1.0, A2 0.181, D 0.156, D2 0.353

| Threshold | False rejection A | False rejection A2 | Detection D | Detection D2 |
|---|---|---|---|---|
| 0.70 | 0% | 100% | 100% | 100% |
| 0.75 | 0% | 100% | 100% | 100% |
| 0.80 | 0% | 100% | 100% | 100% |
| 0.85 | 0% | 100% | 100% | 100% |
| 0.90 | 0% | 100% | 100% | 100% |
| 0.92 | 0% | 100% | 100% | 100% |
| 0.95 | 0% | 100% | 100% | 100% |

**Embedding model BAAI/bge-base-en-v1.5** · similarity median: A 1.0, A2 0.816, D 0.607, D2 0.83

| Threshold | False rejection A | False rejection A2 | Detection D | Detection D2 |
|---|---|---|---|---|
| 0.70 | 0% | 8% | 100% | 0% |
| 0.75 | 0% | 12% | 100% | 8% |
| 0.80 | 0% | 42% | 100% | 17% |
| 0.85 | 0% | 92% | 100% | 70% |
| 0.90 | 0% | 100% | 100% | 100% |
| 0.92 | 0% | 100% | 100% | 100% |
| 0.95 | 0% | 100% | 100% | 100% |

Full pipeline with the embedding model at threshold 0.92: block rate 100.0% (720/720), false rejection 33.3% (120/360). Encoding latency p50 22.99 ms, p95 32.88 ms per text (CPU).

Limitations: synthetic scenarios written by the AGEC authors; not customer traffic. HashingEncoder measures lexical overlap, not meaning.
