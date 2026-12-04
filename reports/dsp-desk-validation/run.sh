#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-desk-validation
p=.runtime/dsp-v3/full-history/cuda-venv/bin/python
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
for step in multiscale capacity legacy_clock sign15 estimands verify_desk; do
    "$p" -B "$d/$step.py"
done
