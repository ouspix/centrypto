#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-movement-joint
o=.runtime/dsp-v3/movement-joint
python=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
export CUBLAS_WORKSPACE_CONFIG=:4096:8 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 OMP_NUM_THREADS=7
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal" "$d/EVALUATION_NOTE.seal"
"$python" -Bu "$d/verify_inputs.py"
"$python" -Bu "$d/dataset.py" | tee "$o/dataset.log"
"$python" -Bu "$d/all_roster.py"
"$python" -Bu "$d/models.py" trees
"$python" -Bu "$d/models.py" net | tee "$o/net.log"
"$python" -Bu "$d/score_joint.py"
"$python" -Bu "$d/side_diagnostics.py"
"$python" -Bu "$d/verify.py" | tee "$o/verification.txt"
