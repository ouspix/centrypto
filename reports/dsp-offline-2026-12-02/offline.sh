#!/usr/bin/env bash
# Run from the verified checkout. Requires only local, frozen inputs and a CPU.
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-offline-2026-12-02
r=.runtime/dsp-v3/offline-20261202
py="${PYTHON_BIN:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=3 MKL_NUM_THREADS=2
case "${1:-}" in
  tests)
    "$py" "$d/replay/test_offline.py" -v
    "$py" "$d/replay/verify_archive.py"
    "$py" "$d/economics/test_offline_economics.py" -v
    "$py" -m unittest discover -s "$d/scoring" -p test_scoring.py -v
    ;;
  walk)
    "$py" "$d/direction/walk.py"
    "$py" "$d/direction/riskset.py"
    "$py" "$d/direction/replay_frozen.py"
    ;;
  forecast)
    shift
    "$py" "$d/direction/replay_frozen.py" "$@"
    ;;
  score)
    "$py" "$d/scoring/score.py" "$r/direction/predictions.parquet" "$r/scoring"
    "$py" "$d/scoring/verify.py" "$r/direction/predictions.parquet" "$r/scoring"
    "$py" "$d/scoring/export.py" "$r/scoring" "$d/scoring"
    ;;
  economics)
    "$py" "$d/economics/adjudicate.py"
    "$py" "$d/economics/reprice.py"
    ;;
  *)
    echo "Usage: bash $d/offline.sh {tests|walk|forecast [--month YYYY-MM]|score|economics}" >&2
    exit 2
    ;;
esac
