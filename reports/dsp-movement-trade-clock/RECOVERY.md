# Replay and recovery

This study consumes the frozen alert ledger from [the scaling study](../dsp-movement-scaling/RECOVERY.md), the original movement event catalog from [the movement archive](../dsp-movement-detection/RECOVERY.md), and the native historical prices and original boundary data referenced there. It verifies the old alert and event tapes against their original artifact receipts. Exact timestamps enter outcome adjudication only. Reservoir and Ironflow are pinned to immutable datasets. SQD logs the native block range and request timestamp. Tardis is restricted to the free December 1 files, using their exchange timestamps. The models are represented by their frozen decisions and scores in this replay.

Restore the new runtime output archive into a checkout with no colliding files. In WSL, from the repository root:

~~~bash
archive=/mnt/g/Backup/Centrypto-DSP-movement-trade-clock-20261206
(cd "$archive" && sha256sum -c SHA256SUMS)
tar -xf "$archive/runtime.tar" --keep-old-files
bash reports/dsp-movement-trade-clock/run.sh
~~~

Use `CENTRYPTO_DSP_PYTHON` for a Python 3.12 environment with NumPy, pandas, PyArrow, scikit-learn and DuckDB. Default replay uses cached inputs and makes no network requests. Pass `--fetch` to recreate the remote captures or retry failed windows. It uses public archive queries, explicit historical dates, and no market feed or execution service. The Reservoir downloader stops submitting requests when it encounters HTTP 429. Resume after the advertised retry interval. Completed day and window files are reused after digest checks. The [artifact manifest](ARTIFACTS.json) records the verified backup location, archive hash and each extracted file digest.
