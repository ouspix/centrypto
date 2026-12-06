# Replay the frozen warning decisions

The starting point is the joint warning study at commit `97c72cd`. The two trees, neural checkpoint, normalizer, candidate scores and model picks were already frozen. The primary replay intersects the same historical eligibility grid with a revised outcome catalog. It runs on CPU and requires no database or network once the source tapes are restored. [Joint model recovery](../dsp-movement-joint/RECOVERY.md) · [Earlier exact-timestamp archive](../dsp-movement-trade-clock/RECOVERY.md)

The local working output is under `.runtime/dsp-v3/joint-clock/`. A verified second copy is on **G:\Backup\Centrypto-DSP-joint-clock-20261206\runtime.tar.gz**. The manifest contains the archive digest and individual member digests. Restore from the repository root in a fresh checkout. The extraction command protects pre-existing files. Restore upstream archives using the two guides above and their dependencies. [Archive manifest](ARTIFACTS.json)

~~~bash
archive=/mnt/g/Backup/Centrypto-DSP-joint-clock-20261206
(cd "$archive" && sha256sum -c SHA256SUMS)
tar --keep-old-files -xzf "$archive/runtime.tar.gz"
bash reports/dsp-joint-clock/run.sh
~~~

Use the historical research environment or set `CENTRYPTO_DSP_PYTHON` to an equivalent interpreter. It needs NumPy, pandas, PyArrow, scikit-learn, PyTorch, DuckDB and the other original study dependencies. The source retrieval option additionally uses curl, DuckDB HTTPFS and psycopg. Wall-clock receipt times describe archive retrieval. Trade times and alert times are historical UTC milliseconds.

## Inspect or independently refetch the evidence

- `targets.parquet` links a decision to its requested contract windows and rearm checks. `windows.parquet` records the frozen anchor, width, path mask and contract identity.
- `final-window-ledger.parquet` records each of the 15,810 acceptance decisions, original status, validation method, source, digest and actual crossing time where accepted. For archived hourly validation, join the window's UTC hour and symbol to `hours/validated.parquet`, the retained whole-hour prints and the venue candle response. Upstream records use the original trade-clock archive.
- `timestamps.parquet` gives one row for each of the 5,098 scheduled clocks. `first-time-witnesses.parquet` contains the coins and prints witnessing the earliest provable millisecond, including warnings arriving too late. In the compact export, an empty earliest timestamp means there is no proved crossing time. `no_new_episode` identifies an empty eligible window. A simultaneous first millisecond alone cannot identify a unique coin. [3,037-clock extract](evidence/target-alerts.csv)
- `frozen-alert-replay.parquet` has the old and new verdict for each unchanged model decision. `joint_hit` requires a verified first coin, its first side and at least 60 seconds of lead. `could_hit` also allows outcomes still compatible with the evidence. The scorecard and block comparisons retain all original alert slots.
- `trade-days/`, `ironflow/`, `tardis/`, `portal/`, `recorder/`, `hours/` and `blocks/` retain source records or receipts. A successful native block response had to span the requested interval with consecutive block heights and monotone timestamps. The downloader stored filtered target prints, native trade IDs and range evidence. Failed requests and disagreements remain in the archive.

For a **new retrieval vintage**, run `bash reports/dsp-joint-clock/run.sh --fetch` in a separate recovery checkout with the upstream archives. The archived database source is `ordered_shadow.public_market.observation`, with `source='hl_trade'`. The reader uses a repeatable, read-only snapshot and the existing protected research connection file. The stored export includes only the selected market prints, timestamps and receipt clocks. Service availability, later corrections and public rate limits can change a fresh retrieval. Running the default command against the archived evidence reproduces this report.
