# Sources, recovery and reproduction

The checkout is `/srv/centrypto-checkpoint` on the Centrypto-Recovery WSL filesystem. Windows can reach it at `\\wsl.localhost\Centrypto-Recovery\srv\centrypto-checkpoint`. The branch at intake was `codex/checkpoint-2026-11-15`, HEAD `14e4d1af7c870079e6a66d3b4c75abc592a57088`. Other application work was already present in the checkout. This report has its own directory, and its runtime root is `.runtime/dsp-v3/measurement-20261202`. All times in the report are UTC except journal records that carry their own explicit offset. [Pinned report](../dsp-continuation-2026-12-02/README.md)

| Material | Storage and verification |
|---|---|
| New report, code and compact evidence | This directory. The manifest covers every report artifact except the manifest itself. Git preserves that file with the report. |
| Three live study ledgers | Original parent under `.runtime/dsp-v3/forward-60d`, forecast and risk v2 under `.runtime/dsp-v3/continuation-20261202`. Online backups under the new runtime's `snapshots/20261202T165541Z` and `snapshots/20261202T170756Z` passed SQLite quick checks. Each has a separate consistency point and SHA. A common conservative clock was used for historical views of each backup. |
| Immutable inference dependencies | `.runtime/dsp-v3/measurement-20261202/registered-inference-recovery.tar.gz` contains 140 verified members, including frozen weights, calibrators, inference and parent software, unit files, registration evidence and the dated ledger. Archive paths are checkout-relative. Restore into an **empty independent directory** and compare digests before pointing any service at it. Using a backup as a new live ledger would lose later observations. |
| Historical markets, execution and planning | Pinned artifact index covers 36 inputs, including the read-only execution DuckDB, native minute tape, original forecasts and daily planning scores. Every immutable item verified by digest. The shared research ledger grew after that earlier index: its recorded byte prefix verified. The updated ledger snapshot in this review's recovery bundle has the same digest observed before and after the service recovery. |
| Current run-in input bundles | `.runtime/dsp-v3/forward-60d/live/<origin>`. The two Parquet files and two JSON files are independently verified against the parent ledger and shadow commitment. Its `feed/<origin>.json` files carry the producer's publication clock. |
| New large results | New runtime's `economics/event-curves.parquet`, `economics/calendar.csv.gz`, `endpoint/fixtures/`, and `design/`. These derived artifacts and the observed and fixture logs have separate entries in the manifest. |
| Runtime dependencies | The registered environment uses Python 3.12.3, PyTorch 2.7.1+cu128, NumPy 2.3.5, pandas 2.2.3, DuckDB 2.0.1 and PyArrow 26.0.1. Historical and simulation work ran on CPU. Live inference specifically needs the WSL GPU bridge, a running original market feed, reachable public endpoints and enough local disk space. |

The registered inference recovery pack and SQLite backups are actual recoverable files on this WSL volume. No independent off-host copy of these backups, the complete market archive, CUDA environment or live input folders was verified. The small dependency tarball already in the pinned report can restore source files. A clean Git checkout alone cannot reconstruct receipt-timed streams, unpublished market history, exact weights, missing forecasts or original Windows GPU availability. [All original artifact locations](../dsp-continuation-2026-12-02/evidence/artifact-index.json) · [Preservation results](evidence/preservation.json) · [First backup receipts](evidence/baseline-backup.json) · [Second backup receipts](evidence/post-recovery-backup.json)

## Verification

Run the following from the checkout root in Centrypto-Recovery. The first command verifies the committed evidence with only standard Python. Use `--runtime` to check the pinned local outputs and snapshots as well. The original inference checks require the recovered environment and frozen files. The historical, future-design and endpoint pages give their full input and reproduction commands. Independent fixture commands below avoid changing live studies.

```bash
N=reports/dsp-measurement-2026-12-02
C=reports/dsp-continuation-2026-12-02
P=.runtime/dsp-v3/full-history/cuda-venv/bin/python
export PYTHONPATH=.runtime/dsp-v3/forward-60d/software/src:.runtime/dsp-v3/forward-60d/software/examples
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
python3 -B "$N/operations/manifest.py"
python3 -B "$N/operations/manifest.py" --runtime
python3 -B "$N/operations/preservation.py"
"$P" -B "$C/src/ops.py" verify
"$P" -B "$N/operations/test_health.py"
"$P" -B "$N/endpoint/test_endpoint.py"
"$P" -B "$N/economics/test_economics.py" -v
"$P" -B "$N/economics/test_prospective_report.py" -v
"$P" -B "$N/design/verify.py"
```

Nine operational fixtures, six endpoint tests and four accounting/endpoint-publication tests passed. An independent simulation check reproduced 72 null-rate bounds and performed 60 analytic Gaussian checks. The archived later size gain was also recomputed directly from the 123 exposed daily rows, including the partial December 1 date. The new design used the separate preregistered cutoff of November 30. [Archived score cross-check](evidence/archived-comparisons.json) · [Simulation verification](design/verification.json)

[Measured issuance and recovery](operations/README.md) · [Endpoint fixture outputs](endpoint/fixture-evidence.json) · [Economic methods and controls](economics/README.md) · [Planning data, seeds and simulations](design/README.md)
