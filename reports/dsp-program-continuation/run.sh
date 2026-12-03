#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-program-continuation
r=.runtime/dsp-v3/program-20261203
py="${PYTHON_BIN:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
case "${1:-}" in
  context|direction|data|cheap|representation|economic|events|inventory|pool|opportunities|synthetic|risk_use|transport|audit_results|modality_slices|har|seal_artifacts|seal_addendum|summarize_budget|compare_incumbent|verify)
    mode=$1; shift; exec "$py" "$d/$mode.py" "$@" ;;
  *) echo "See RECOVERY.md for the valid historical stage names" >&2; exit 2 ;;
esac
