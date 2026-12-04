#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-program-closeout
p="${PYTHON_BIN:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
export OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 OMP_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
case "${1:-}" in
  download|venue|overlap|atlas|audio|ssl_gate|witness_tape|verify|package) step="$1"; shift; exec "$p" -B "$d/$step.py" "$@" ;;
  *) echo "Use download, venue, overlap, atlas, audio, ssl_gate, witness_tape, verify or package" >&2; exit 2 ;;
esac
