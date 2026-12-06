#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-detection-1m
o=.runtime/dsp-v3/movement-detection-1m
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal"
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 MPLCONFIGDIR="$PWD/$o/mpl"
py=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
plot=${CENTRYPTO_PLOT_PYTHON:-.runtime/dsp-v3/zip-extension/foundation-env/bin/python}
"$py" -B "$d/minute_study.py" 2>&1 | tee "$o/training.log"
"$py" -B "$d/score_cadence.py" 2>&1 | tee "$o/replay.log"
"$py" -B "$d/verify.py" 2>&1 | tee "$o/verification.txt"
"$plot" -B "$d/plot.py"
