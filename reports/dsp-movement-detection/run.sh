#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-detection
r=.runtime/dsp-v3/movement-detection
p=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
plot=${CENTRYPTO_PLOT_PYTHON:-.runtime/dsp-v3/zip-extension/foundation-env/bin/python}
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
export MPLCONFIGDIR="$PWD/$r/mpl"
mkdir -p "$r"
sha256sum -c "$d/PROTOCOL.seal"
for step in benchmark catalog features score_movement verify; do
    "$p" -B "$d/$step.py" 2>&1 | tee "$r/$step.log"
done
"$plot" -B "$d/plot.py"
