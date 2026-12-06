#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-trade-clock
o=.runtime/dsp-v3/movement-trade-clock
python=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=4 MKL_NUM_THREADS=2
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal"
if [[ ${1:-} == --fetch ]]; then
    for step in trade_input ironflow portal portal_minutes tardis_sample; do
        "$python" -B -u "$d/$step.py" 2>&1 | tee "$o/$step.log"
    done
fi
"$python" -B -u "$d/exact_replay.py" 2>&1 | tee "$o/replay.log"
"$python" -B "$d/summary.py" 2>&1 | tee "$o/summary.log"
"$python" -B "$d/verify.py" 2>&1 | tee "$o/verification.txt"
