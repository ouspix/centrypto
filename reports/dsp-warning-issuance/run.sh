#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-warning-issuance
o=.runtime/dsp-v3/warning-issuance
p=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
plot=${CENTRYPTO_PLOT_PYTHON:-.runtime/dsp-v3/zip-extension/foundation-env/bin/python}
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=7 MKL_NUM_THREADS=2 CUBLAS_WORKSPACE_CONFIG=:4096:8
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal"
"$p" -Bu "$d/inputs.py"
"$p" -Bu "$d/predict.py"
"$p" -Bu "$d/transfer.py" prepare
if [[ "${1:-}" == "--fetch" ]]; then
    for source in reservoir recorder tardis sqd; do
        "$p" -Bu "$d/transfer.py" "$source"
    done
fi
if [[ "${1:-}" == "--fetch" || "${1:-}" == "--reconcile" ]]; then
    "$p" -Bu "$d/transfer.py" early
    "$p" -Bu "$d/transfer.py" late
    if [[ "${1:-}" == "--fetch" ]]; then
        "$p" -Bu "$d/transfer_hours.py" fetch
    fi
    "$p" -Bu "$d/transfer_hours.py" validate
    "$p" -Bu "$d/transfer.py" combine
fi
"$p" -Bu "$d/score.py" outer
"$p" -Bu "$d/score.py" transfer
MPLCONFIGDIR="$PWD/$o/mpl" "$plot" -Bu "$d/chart.py"
"$p" -Bu "$d/verify.py" | tee "$o/verification.txt"
