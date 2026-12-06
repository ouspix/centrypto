# Replay and output recovery

The sealed protocol, source and compact evidence are committed together. Restore the native inputs and prior opportunity tapes via the [movement precursor recovery guide](../dsp-movement-precursors/RECOVERY.md). The optional forecast inputs used for experiment 5 are available through the [first movement study](../dsp-movement-detection/RECOVERY.md), [desk validation](../dsp-desk-validation/RECOVERY.md), [Binance parity follow-up](../dsp-binance-parity/RECOVERY.md), and the [whole-program archive](../dsp-program-continuation/RECOVERY.md). Each exact input path and registered digest is listed in [native and reference inputs](evidence/input-verification.json) and [older forecast inputs](evidence/legacy-inputs.json). The script checks the sealed protocol and requires the inherited artifacts to match their original manifest hashes. No network, application, database or live feed is required.

From the repo root, use the existing Python 3.12 environment with NumPy, pandas, PyArrow, scikit-learn, SciPy and CPU-capable PyTorch. Override its location with `CENTRYPTO_DSP_PYTHON`. Versions and thread settings are in [the environment receipt](evidence/environment.json).

~~~bash
bash reports/dsp-movement-scaling/run.sh
~~~

The validated second copy is at **G:\Backup\Centrypto-DSP-movement-scaling-20261206\runtime.tar**. It contains every candidate’s score at each scheduled opportunity, the selected alert for each arm, the full daily and paired evidence, and run and regression receipts. The main score tape keys are `origin` (UTC milliseconds), `asset` (the permanent roster index), and `stage`. Raw assembly scratch matrices rebuild from the input archives. Use a checkout without colliding runtime output paths and then extract from the repo root.

~~~bash
archive=/mnt/g/Backup/Centrypto-DSP-movement-scaling-20261206
(cd "$archive" && sha256sum -c SHA256SUMS)
tar -xf "$archive/runtime.tar" --keep-old-files
~~~

[Artifact manifest with every member digest](ARTIFACTS.json) · [Regression results](evidence/verification.txt)
