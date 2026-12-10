#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../../.."
python="${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
study=reports/dsp-three-percent/full-history/scaled/paired-trades
for step in windows replay verify; do
  "$python" -u "$study/$step.py"
done
