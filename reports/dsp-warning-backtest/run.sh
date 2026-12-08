#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-warning-backtest
o=.runtime/dsp-v3/warning-backtest
py=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
export OPENBLAS_NUM_THREADS=2
sha256sum -c "$d/PROTOCOL.seal"
"$py" -Bu "$d/inputs.py"
if [[ "${1:-}" == "--fetch" ]]; then
    for source in reservoir recorder tardis sqd; do
        "$py" -Bu "$d/fetch.py" "$source"
    done
fi
"$py" -Bu "$d/prices.py" early
"$py" -Bu "$d/prices.py" late
"$py" -Bu "$d/trading_replay.py" candle
"$py" -Bu "$d/trading_replay.py" tick
"$py" -Bu "$d/optimistic.py"
"$py" -Bu "$d/verify.py" | tee "$o/verification.txt"
"$py" -Bu "$d/report.py"
