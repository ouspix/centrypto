#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
export CUBLAS_WORKSPACE_CONFIG=:4096:8
python="${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
study=reports/dsp-three-percent/full-history/scaled
for step in scaled_data scaled_net scaled_score verify; do
  "$python" -u "$study/$step.py"
done
