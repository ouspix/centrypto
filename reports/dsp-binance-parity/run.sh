#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-binance-parity
p=.runtime/dsp-v3/full-history/cuda-venv/bin/python
export OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 OMP_NUM_THREADS=2
if [[ $# -gt 0 ]] && [[ "$1" == --fetch ]]; then
    "$p" -B "$d/fetch.py"
fi
"$p" -B "$d/replay.py"
"$p" -B "$d/verify.py"
