#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-precursors
o=.runtime/dsp-v3/movement-precursors
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal"
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 MPLCONFIGDIR="$PWD/$o/mpl"
py=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
plot=${CENTRYPTO_PLOT_PYTHON:-.runtime/dsp-v3/zip-extension/foundation-env/bin/python}
for n in audit_reference missed_moves pattern_features pattern_score native_examples; do
    "$py" -B "$d/$n.py" 2>&1 | tee "$o/$n.log"
done
"$py" -B "$d/verify.py" 2>&1 | tee "$o/verification.txt"
"$plot" -B "$d/plot_examples.py"
