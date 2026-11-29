# Mark and oracle collector repair

During the November 27 warm-up, three receipt gaps exceeded the frozen 20-second limit. The earlier request had already completed and the next request had yet to start. Times below are UTC.

| Earlier receipt | Next receipt | Time before next request started | Next request duration |
| --- | --- | ---: | ---: |
| 16:10:03.814 | 16:10:30.927 | 26.653 s | 0.460 s |
| 16:15:01.207 | 16:15:54.813 | 53.343 s | 0.263 s |
| 16:45:06.617 | 16:45:33.492 | 26.624 s | 0.251 s |

All three gaps coincided with the five-minute candle rollover. Candle receipts clustered at the edges of each gap. For example, 115 candle versions carried the 16:15:54 receipt second after a 49-second lull. The collector recorded no request errors in those intervals. This identifies a stall before request dispatch in the shared collector. That version did not time candle processing, database commits or host scheduling, so the archive cannot apportion the stall among them.

At 17:05:59 UTC on November 27, WSL split mark/oracle polling into its own process. It polls the same public endpoint every ten seconds using a monotonic schedule, attaches the original wall-clock request and receipt times, and sends the sample to a separate SQLite writer. Candle and news capture use the original functions through a service override. Slow SQLite commits are logged. The first reported slow mark write after cutover took 1.56 seconds. The original freeze, protocol, evaluator, candle/news admission rules, and gap and funding tolerances are preserved. The repair does not fill historical gaps.

[Original lock](lock.json) · [Isolated runner](isolated_capture.py) · [Mark service](centrypto-ordered-short-marks.service) · [Candle/news override](capture-isolation.conf) · [Write-lock regression test](verify_capture_isolation.py)

Across the first 28 samples after cutover, including the 17:10 UTC candle rollover, the maximum receipt gap was 10.463 seconds. No gap crossed 20 seconds. Candle capture resumed, and all 38 original frozen hashes matched. The SQLite contention test acquired a write lock while samples continued, then verified their original receipt timestamps after the writer drained. [Deployment verification and hashes](capture-repair-check.json)

## November 29 follow-up

The mark service restarted after the shared archive held SQLite's writer lock longer than the initial three retries. The November 29 journal records failures at 12:00:57, 12:10:56 and 12:25:55 CET. A 12:45 candle transaction took 31.69 seconds and the mark writer recovered after two retries. Mark acquisition was isolated, but its bounded retry count could still terminate the process and discard its in-memory queue.

The mark writer now retries SQLite busy and locked errors for up to five minutes and writes accumulated receipts in batches. Other SQLite errors still stop the service. The collector keeps original request and receipt times during delayed commits. The mark service reloaded at 12:56:27 CET. The original lock and valuation code still govern the study. The earlier deployment check preserves provenance for the November 27 repair.

All 38 frozen file hashes matched. A 35-second write lock on a scratch archive retained all 38 sampled receipts with their original timestamps. The three automated repair tests passed.
