# Capture audit and recovery incident

**Cutoff: December 2, 2026 at 17:07:56 UTC.** Across the 17 h 18 min since run-in began, 79 of 208 scheduled forecast batches (38.0%) were acknowledged in time. There were 127 recorded misses and two overdue origins without a batch record. No issued batch had a late or missing acknowledgment. The original committed snapshot covered two on-time batches, 28 eligible forecasts and 14 complete paths. It described those two boundaries accurately. [Original probe](../../dsp-continuation-2026-12-02/evidence/operating-status.json) · [Current machine-readable audit](../evidence/current/health.json)

| Scope at cutoff | Scheduled origins | Shadow on time | Shadow missed / overdue without row | Risk v2 on time / missed | Parent issued on shared grid |
|---|---:|---:|---:|---:|---:|
| Last hour | 12 | 0 | 10 / 2 | 0 / 12 | 0 |
| Last six hours | 72 | 0 | 70 / 2 | 0 / 72 | 0 |
| Last 24 hours, beginning at run-in start | 208 | 79 | 127 / 2 | 79 / 129 | 90 |
| Registered December 3–January 29 study | 0 elapsed | 0 | 0 / 0 | 0 / 0 | — |

The separate parent study had 300 elapsed origins including its own earlier run-in, 166 issues and 134 misses. Counts for the parent in the table are restricted to the child's schedule. The last parent issuance was the 08:55 origin, recorded at 08:55:08.030. The parent records a pre-commit timestamp and provides no separate post-commit acknowledgment. [Complete shadow/risk/parent grid](../evidence/current/origins.csv.gz) · [Parent's own grid](../evidence/current/parent-origins.csv.gz)

The last shadow computation finished at 08:10:09.557 and was acknowledged at 08:10:09.694. The risk sidecar wrote its intention at 08:10:10.009 and acknowledged it at 08:10:10.089. Median / 95th / longest shadow availability was 9.540 / 44.766 / 53.518 seconds after the boundary, against its 55-second deadline. Risk availability was 10.108 / 45.042 / 54.075 seconds against 58 seconds. All 107 origins from 08:15 through 17:05 lacked on-time forecasts. The audit flags overdue origins even if a failed worker has been unable to append its registered miss. Restart gaps are reported as runs of affected scheduled origins. Earlier gaps cannot all be attributed to a restart. [Pre-recovery snapshot](../evidence/before/health.json) · [Post-attempt audit](../evidence/current/health.json)

## Inputs, labels and availability clocks

Of the 1,106 contract rows on acknowledged origins, 1,103 were eligible. kPEPE abstained three times for a missing complete current bar. All other instruments were eligible on all 79 issued origins. Size endpoints exist for all 1,103 eligible contracts. There are 1,102 validated five-minute paths. The unresolved kPEPE path from 00:40 has a usable size endpoint and remains eligible for retry through December 5 at 00:45. No outcome had expired. There were 3,224 recorded settlement attempts in the retry table, including initial attempts. Median complete-path receipt was 56.220 seconds after the five-minute interval ended, the 95th percentile 58.874 seconds, and the maximum 119.588 seconds. The incomplete path was about 16 h 23 min past maturity. Relative to all 2,912 scheduled contract opportunities, only 37.9% had a size endpoint. [By instrument, feature and time window](../evidence/current/health.json)

There were 316 verified input-file hashes, 139 hash comparisons for frozen parent and child source/weights/configuration (some files are shared) and no schema, TTL, model or clock violations in the issued records. The three daily ETF return channels for GLD, SPY and USO were absent on all 1,106 issued contract rows. Executed trade imbalance was missing in 31 rows and the five-minute COIN proxy in 84. Each missing channel retained its mask. The 79 issued bundles each contained the expected two Parquet schemas. All 358,341 overlapping candle rows had assigned availability equal to their candle close. All 1,263,104 side-input rows had assigned availability by the cutoff. These counts include the same historical bar in multiple rolling inputs. [Schema, host and network probes](../evidence/current/dependencies.json) · [Per-bundle input clocks](../evidence/current/input-clocks.csv.gz)

The source event times the trade, quote or bar. Its assigned availability controls the historical as-of join. Archived candle availability at close and exchange/daily publication conventions remain assumptions. The recorder tracks actual receipt for its captured stream. The parent filters those receipts through origin + 1 second. The local summary file itself was published a median 1.409 seconds after the origin, after the cutoff applied to the individual receipts. Receiving inputs, finishing inference, acknowledging durable availability and receiving outcomes are five different clocks.

## Incident and service boundary

At the 16:55 baseline backup, the shadow and sidecar appeared active. The shadow had already missed over eight hours. Its ledger contained 133 CUDA errors during issue attempts from 08:15 through 08:55. By 16:55, a new process using the standard WSL NVIDIA library failed in the dynamic loader with exit 127. The public venue returned HTTP 200, the parent public feed was still publishing, Linux had approximately 820 GiB free, and Windows independently reported an RTX 4080 on driver 621.47. The issue is reproducible with a GPU-only probe, irrespective of model scores. [Pre-restart units and logs](../evidence/recovery-before.txt) · [Dependency probe](../evidence/current/dependencies.json)

At 16:58 UTC the unchanged shadow service was restarted. For the diagnostic, two research units temporarily resolved libraries directly from the installed matching Windows driver package. One isolated PyTorch matrix multiplication succeeded, but subsequent ordinary and systemd-launched processes failed with no CUDA device. The guest kernel reported `dxgvmb_send_create_process: create_process failed -75`. The two temporary service overrides were removed at 17:02:30, and the original shadow unit was restarted again. A subsequent check of all eleven original service and timer files matched their registered definitions byte for byte. At 17:07:56 the shadow was auto-restarting, with no forecast at the 17:00 or 17:05 boundaries. Its worker initializes CUDA before entering its issuance **or settlement** loop. The risk sidecar and public-feed service remained available. The missed intervals and retries are preserved. [Restart transcript](../evidence/recovery-attempt.txt) · [All installed units](../evidence/installed-units.json) · [Registered recovery instructions](../../dsp-continuation-2026-12-02/OPERATIONS.md)

The exact dependency check that still fails is `/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,driver_version --format=csv,noheader` inside Centrypto-Recovery. The registered CUDA Python cannot allocate a GPU tensor. Windows supplies WSL's GPU driver. A host-level reset would interrupt another running WSL PostgreSQL distribution and other collectors. That maintenance is outside this research run. After an operator restores the Windows/WSL GPU bridge in a coordinated window, verify a fresh GPU allocation under the service account, restart the registered shadow service, allow the existing parent issue timer to run, and check several consecutive five-minute origins and native settlements. The current evidence cannot establish sustained operation. [NVIDIA CUDA on WSL guide](https://docs.nvidia.com/cuda/wsl-user-guide/)

## Commands and alarm thresholds

From the repository root in Centrypto-Recovery, make a unique SQLite backup with committed WAL content. Each source is opened read-only. The backup API takes a consistent snapshot of each database independently. For a common audit time use the earliest backup start. Retain the receipt and all three backups together.

```bash
N=reports/dsp-measurement-2026-12-02
R=.runtime/dsp-v3/measurement-20261202
P=.runtime/dsp-v3/full-history/cuda-venv/bin/python
S=$(python3 -B "$N/operations/backup.py")
T=$(python3 -c 'import json,sys; print(min(r["start_ms"] for r in json.load(open(sys.argv[1]))))' "$S/receipts.json")
OUT="$R/health/$(basename "$S")"
python3 -B "$N/operations/health.py" --snapshot "$S" --asof-ms "$T" --output-dir "$OUT"
"$P" -B "$N/operations/dependencies.py" --snapshot "$S" --at "$T" --output "$OUT"
```

Running `health.py --output-dir "$OUT"` without snapshot arguments also takes read transactions on the live ledgers. The JSON names each operational alarm. Any overdue, missed, unacknowledged or late issue in the past hour on any of the three schedules triggers an issuance alarm. A shadow acknowledgment older than two origins, any due path outstanding more than one hour, any expired size/path, a fully absent channel, or any integrity/clock violation triggers the corresponding diagnostic. Feature assets, masks and maximum observed ages support investigation. Optional-input absence is a coverage alert. These diagnostics neither choose models nor trigger live restarts.

Recovery fixtures exercise the frozen writer against disposable WAL databases. They verify the crash window between durable issuance and acknowledgment, immutable misses, duplicate prevention, rollback, actual backup visibility, input tampering, retry grace and independent source alarms. [Tests and recorded results](recovery-fixtures.txt) · [Read-only health command](health.py) · [Backup command](backup.py)

The supplemental one-time endpoint timer is enabled for February 1 at 00:17 UTC. The registered evaluation first becomes eligible at 00:05, and the existing daily unit runs at 00:07:45. The supplemental service first captures a fresh SQLite backup and publishes the mature economic tables. It then verifies the official final artifact and publishes the forecast overlay. Systemd retries a failed run. [Installed schedule](../evidence/endpoint-timer.txt) · [Endpoint implementation](../endpoint/README.md)
