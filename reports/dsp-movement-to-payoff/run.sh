#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python="${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
study=reports/dsp-movement-to-payoff
if [[ $# -eq 0 ]]; then
  set -- lineage paired panel continuation continuation_accounts payoff_eval analysis forecast_diagnostics strict_endpoints verify
fi
for stage; do
  "$python" -u "$study/$stage.py"
done
