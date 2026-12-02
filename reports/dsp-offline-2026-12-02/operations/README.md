# Research experiment retirement

The user ended prospective research on December 2, 2026. Shutdown began at **22:40:25.662 UTC** and finished at **22:40:28.776 UTC**. The official status for trial 16 (original five-minute forecast) and trials 18, 19, 20 and 22 (continuation size, timing and two sizing policies) is **stopped by user scope change**. This disposition supplements their original registrations. Trial 21 is the previously completed historical pilot. The historical search ledger and all original error allocations keep their original bytes. [Disposition and snapshot counts](retirement.json) · [Ledger fingerprint](ledger-before.sha256) · [UTC stop log](stop-utc.txt)

| Unit in the recovery user's systemd manager | Verified stop state |
|---|---|
| centrypto-dsp-forward-issue.timer, centrypto-dsp-forward-settle.timer, centrypto-dsp-forward-daily.timer | Inactive and disabled |
| centrypto-dsp-continuation-report.timer, centrypto-dsp-measurement-endpoint.timer | Inactive and disabled |
| centrypto-dsp-continuation.service, centrypto-dsp-risk-v2.service | Inactive and disabled |
| centrypto-dsp-forward-issue.service, centrypto-dsp-forward-settle.service, centrypto-dsp-forward-daily.service | Inactive static units. Their timers were disabled. |
| centrypto-dsp-continuation-report.service, centrypto-dsp-measurement-endpoint.service | Inactive static units. Their timers were disabled. |

The five timer targets and two long-running observers were identified by their installed commands and trigger relationships. The forward daily command also mutates the trial ledger. The forward feed is a raw market-data collector and remains active along with shared collection and application workloads. Both PostgreSQL listeners answered TCP probes on 127.0.0.1, ports 5432 and 5544. Port 5544 is a TCP listener without a matching Unix socket. [Unit dependencies](unit-dependencies.txt) · [Before](before.txt) · [After](after.txt) · [Preserved services](preserved.txt)

| Experiment records already collected | At shutdown |
|---|---:|
| Original forward ledger, run-in origins issued / marked missed | 78 / 16 |
| Original forward ledger, study origins issued / marked missed | 129 / 144 |
| Original predictions / stored outcomes across phases | 2,898 / 2,863 |
| Continuation run-in batches acknowledged on time / marked missed | 119 / 156 |
| Continuation run-in forecast rows / label rows | 1,666 / 1,629 |
| Risk-v2 run-in intentions / acknowledgments, in batches | 275 / 119 |
| Continuation scored-study batches by shutdown | 0 |

Counts describe stored operational observations. Pending schedule slots remain in place. The latest stored origin across the three ledgers was December 2 at 22:40 UTC. No performance number in the offline investigation comes from these records.

SQLite online backups bracket the stop. Each of the three pre/post backup pairs has identical SHA-256 contents. The post-stop set is also in the new runtime under operations/retired. The registered-inference-recovery archive contains the frozen models, registrations, software and original error ledger. To inspect these records, unpack the verified output backup into a **separate directory**, use SQLite URI mode=ro&immutable=1, and extract the inner inference archive there if needed. No service activation is necessary. [Before backup receipts](before-backup.json) · [After backup receipts](after-backup.json) · [Backup instructions](../RECOVERY.md)
