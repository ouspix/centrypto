#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-scaling
o=.runtime/dsp-v3/movement-scaling
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=8 MKL_NUM_THREADS=2
python=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal"
for step in scaling feature_tests ranking legacy score verify; do
    "$python" -B -u "$d/$step.py" 2>&1 | tee "$o/$step.log"
done
