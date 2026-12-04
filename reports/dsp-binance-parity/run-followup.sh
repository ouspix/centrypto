#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-binance-parity
p=.runtime/dsp-v3/full-history/cuda-venv/bin/python
export OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 OMP_NUM_THREADS=2
for step in labels score five gate venue risk null verify; do
    "$p" -B "$d/followup_$step.py"
done
