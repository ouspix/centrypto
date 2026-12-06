# Reproduction and archive recovery

The sealed protocol and code are in this report directory. The study reads the locked historical input versions and writes results under `.runtime/dsp-v3/movement-detection/`. The read-only sources require no feed or database connection. The input paths and verification digests are recorded in [the input check](evidence/input-verification.json). The original [desk-validation](../dsp-desk-validation/RECOVERY.md), [native-audit](../dsp-native-audit/RECOVERY.md), and [parity](../dsp-binance-parity/RECOVERY.md) recovery guides identify the preceding runtime archives. The prior [trade-window evidence](../dsp-desk-validation/evidence/alert-trade-sources.csv) verifies any raw historical trade block read to refine a crossing. Archived candles and their declared clocks remain the controlling source otherwise.

From the repository root in an environment with these input trees and the existing Python 3.12 scientific environments:

~~~bash
bash reports/dsp-movement-detection/run.sh
~~~

Set `CENTRYPTO_DSP_PYTHON` to an interpreter with NumPy, pandas, PyArrow, scikit-learn and SciPy if the original scientific environment has moved. Set `CENTRYPTO_PLOT_PYTHON` to an interpreter with pandas and matplotlib for the last step. The runner checks the registered input digests before reproducing the benchmark or building new results.

The full opportunity, episode, episode-with-warning-status, warning and confirmation ledgers are in the verified second copy at **G:\Backup\Centrypto-DSP-movement-detection-20261206\runtime.tar**. This includes the per-clock native-close data, matched predictions and calendar-day counts. Restore into an empty copy of the output directory from the repository root. Consult the [artifact manifest](ARTIFACTS.json) for the archive digest and every member's digest.

~~~bash
arc=/mnt/g/Backup/Centrypto-DSP-movement-detection-20261206
(cd "$arc" && sha256sum -c SHA256SUMS)
tar -xf "$arc/runtime.tar" --keep-old-files
.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-movement-detection/verify.py
~~~

The compact [verification receipt](evidence/verification.txt) covers interval timing, rearm under missingness, causal confirmation receipts, causal features, and per-opportunity accounting. The supplemental CSVs and plot in `evidence/` reproduce the main report without opening the full runtime archive.
