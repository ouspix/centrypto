#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
study=reports/dsp-movement-to-payoff/payoff-hurdle
python="${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
export CENTRYPTO_HURDLE_DEVICE="${CENTRYPTO_HURDLE_DEVICE:-cpu}"
export CENTRYPTO_HURDLE_THREADS="${CENTRYPTO_HURDLE_THREADS:-4}"
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 CUBLAS_WORKSPACE_CONFIG=:4096:8
if [[ $# -eq 0 ]]; then
    "$python" -u "$study/experiment.py" seal
    for fold in original july-dev june; do
        bash "$study/run.sh" "$fold"
    done
    "$python" -u "$study/summarize.py"
    "$python" -u "$study/test_followup.py"
else
    fold="$1"
    "$python" -u "$study/experiment.py" train --folds "$fold"
    for stage in proposals endpoints replay_account; do
        "$python" -u "$study/$stage.py" "$fold"
    done
    "$python" -u "$study/recover_primary.py" "$fold"
    requests=.runtime/dsp-v3/payoff-hurdle-audit/primary-recovery/original-request.csv
    if [[ "$fold" == original && -f "$requests" ]]; then
        "$python" -u "$study/recover_blocks.py"
        for round in 1 2 3; do
            "$python" -u "$study/replay_account.py" "$fold"
            "$python" -u "$study/recover_blocks.py" --additional
        done
        "$python" -u "$study/replay_account.py" "$fold"
        "$python" -u "$study/recover_primary.py" "$fold" --sensitivity
        "$python" -u "$study/replay_account.py" "$fold"
        "$python" -u "$study/recover_blocks.py" --sensitivity
    fi
    "$python" -u "$study/replay_account.py" "$fold"
fi
