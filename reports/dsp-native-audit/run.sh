#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-native-audit
r=.runtime/dsp-v3/dsp-native-audit
p=.runtime/dsp-v3/full-history/cuda-venv/bin/python
c=.runtime/dsp-v3/zip-extension/foundation-env/bin/python
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
"$p" -B "$d/native.py"
"$p" -B "$d/mask_gaps.py"
"$p" -B "$d/cohort.py"
"$p" -B "$d/dsp_frontends.py" scattering
"$p" -B "$d/ridge_diagnostic.py"
"$p" -B "$d/dsp_frontends.py" memory
PYTHONPATH="$r/chronos/site:.runtime/dsp-v3/full-history/cuda-venv/lib/python3.12/site-packages" \
    "$c" -B "$d/chronos_benchmark.py"
"$p" -B "$d/alert.py"
"$p" -B "$d/verify_audit.py"
