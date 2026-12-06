# Reproduction and recovery

The sealed protocol and report are in this directory. The input digest check reads native historical files and the two prior study outputs. See the [five-minute movement recovery guide](../dsp-movement-detection/RECOVERY.md), the [one-minute recovery guide](../dsp-movement-detection-1m/README.md#reproduction-and-recovery), and the [verified input digest list](evidence/input-verification.json).

From the repository root, use the existing Python 3.12 environment. The study also accepts `CENTRYPTO_DSP_PYTHON` for the scientific environment (NumPy, pandas, PyArrow, SciPy and scikit-learn) and `CENTRYPTO_PLOT_PYTHON` for the pandas/matplotlib environment. No network, application database, market feed or service is required.

~~~bash
bash reports/dsp-movement-precursors/run.sh
~~~

The verified runtime archive is **G:\Backup\Centrypto-DSP-movement-precursors-20261206\runtime.tar**. It contains the audited frozen alerts, the 290,372 episode/cadence records, every eligible episode/clock score and rank, the new forecast and alert tapes, and the annotated native examples. Restore from the repository root into an empty copy of the output directory.

~~~bash
arc=/mnt/g/Backup/Centrypto-DSP-movement-precursors-20261206
(cd "$arc" && sha256sum -c SHA256SUMS)
tar -xf "$arc/runtime.tar" --keep-old-files
~~~

Compare the outer SHA-256 and exact member digests in [the artifact manifest](ARTIFACTS.json). Runtime outputs are under `.runtime/dsp-v3/movement-precursors/`. The summary tables and figures in `evidence/` substantiate the report without unpacking the full runtime archive.
