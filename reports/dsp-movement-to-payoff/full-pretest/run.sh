#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
python="${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
study=reports/dsp-movement-to-payoff/full-pretest
if [[ $# -eq 0 ]]; then
  bash "$study/run.sh" full
  exec bash "$study/run.sh" submission
fi
mode="${1:-full}"
if [[ $# -gt 0 ]]; then shift; fi
if [[ $# -eq 0 ]]; then
  if [[ "$mode" == submission ]]; then
    set -- dense_panel train score_dense strict_dense compare_fits verify
  else
    set -- dense_panel train score_dense strict_dense verify
  fi
fi
for stage; do
  if [[ "$mode" == submission && ( "$stage" == train || "$stage" == dense_panel ) ]]; then
    "$python" -u "$study/submission.py" "$stage"
  else
    "$python" -u "$study/$stage.py" --mode "$mode"
  fi
done
