#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
d=reports/dsp-joint-clock
o=.runtime/dsp-v3/joint-clock
p=${CENTRYPTO_DSP_PYTHON:-.runtime/dsp-v3/full-history/cuda-venv/bin/python}
export OPENBLAS_NUM_THREADS=1
mkdir -p "$o"
sha256sum -c "$d/PROTOCOL.seal" "$d/HOURLY_VALIDATION.seal"
"$p" -Bu "$d/plan.py"
if [[ "${1:-}" == "--fetch" ]]; then
    for source in reservoir ironflow tardis sqd; do
        "$p" -Bu "$d/sources.py" "$source"
    done
    "$p" -Bu "$d/recorder.py"
fi
"$p" -Bu "$d/adjudicate.py" early
"$p" -Bu "$d/adjudicate.py" late
if [[ "${1:-}" == "--fetch" ]]; then
    "$p" -Bu "$d/hours.py" fetch
fi
"$p" -Bu "$d/hours.py" validate
"$p" -Bu "$d/supplement.py"
"$p" -Bu "$d/joint_replay.py" --level expanded
if [[ "${1:-}" == "--fetch" ]]; then
    "$p" -Bu "$d/blocks.py" fetch
fi
"$p" -Bu "$d/blocks.py" validate
"$p" -Bu "$d/joint_replay.py" --level final
"$p" -Bu "$d/timestamps.py"
if [[ "${1:-}" == "--fetch" ]]; then
    "$p" -Bu "$d/blocks.py" retry
    "$p" -Bu "$d/blocks.py" validate
    "$p" -Bu "$d/joint_replay.py" --level final
    "$p" -Bu "$d/timestamps.py"
fi
if [[ "${1:-}" == "--fetch" ]]; then
    "$p" -Bu "$d/clock_details.py" fetch
fi
"$p" -Bu "$d/clock_details.py" validate
"$p" -Bu "$d/joint_replay.py" --level final
"$p" -Bu "$d/timestamps.py"
"$p" -Bu "$d/verify.py" | tee "$o/verify.log"
