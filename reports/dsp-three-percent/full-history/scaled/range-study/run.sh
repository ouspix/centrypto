#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python="$(git rev-parse --show-toplevel)/.runtime/dsp-v3/full-history/cuda-venv/bin/python"
for stage in range_data network score economics verify; do
  "$python" -u "$stage.py"
done
