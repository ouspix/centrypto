# Reproduce the historical program

## Locations and prerequisites

Use the Centrypto-Recovery WSL distribution. The repository is **/srv/centrypto-checkpoint**, on **F:\WSL\Centrypto-Recovery\ext4.vhdx**. The unchanged historical market archives are in **.runtime/dsp-v3/**. New arrays, forecasts, loaded models, ledger outputs and primary source extracts live in **.runtime/dsp-v3/program-20261203/**. Rejected attempts remain under its rejected-bp-mismatch, modalities-freshness-rejected and before-causal-alignment paths. They are excluded from the accepted runtime backup.

The old verified input+output archives on **G:\Backup\Centrypto-DSP-offline-20261202** supply the base corpus and frozen prediction tape. The new **G:\Backup\Centrypto-DSP-program-20261203** contains runtime.tar, har-addendum.tar and report.tar. [Older recovery package](../dsp-offline-2026-12-02/RECOVERY.md) · [Accepted runtime manifest and hashes](ARTIFACTS.json) · [Exact Python package versions](CONTEXT.json)

Use Python 3.12 and the listed scientific packages. The existing environment uses Torch 2.7.1 built with CUDA support, but this cycle executes on the CPU. The CPU build of Torch 2.7.1 can run the algorithms. Use the original build and CPU platform when comparing low-order numerical reproducibility. The restored checkpoints come from these verified local archives and should be loaded only after source verification.

## Restore to a clean checkout

Start from the user’s evidence reference **182181c53e99b27bf0f6daa377fe8f553fce4027**. Extract the old inputs and outputs after checking their SHA256SUMS as described in the linked guide. Then use the new backup.

~~~bash
old=/mnt/g/Backup/Centrypto-DSP-offline-20261202
new=/mnt/g/Backup/Centrypto-DSP-program-20261203
(cd "$old" && sha256sum -c SHA256SUMS)
tar -xf "$old/inputs.tar"
tar -xf "$old/outputs.tar"
(cd "$new" && sha256sum -c SHA256SUMS)
tar -xf "$new/report.tar"
tar -xf "$new/runtime.tar"
tar -xf "$new/har-addendum.tar"
~~~

The original ZIP is on the Windows host under Downloads and is verified by context.py. The new runtime archive keeps the extracted six source documents. If the ZIP has moved, use the expected hash in CONTEXT.json to verify its local copy. The prior source bundle and relative report links remain readable from the baseline commit.

## Commands

Set PYTHON_BIN to a compatible absolute interpreter when outside the original checkout. Standard output can be captured in a fresh comparison directory. Refit in a hydrated scratch checkout so the published archives and ledger remain immutable.

~~~bash
d=reports/dsp-program-continuation
bash "$d/run.sh" context
bash "$d/run.sh" data
bash "$d/run.sh" inventory
bash "$d/run.sh" opportunities
bash "$d/run.sh" direction
bash "$d/run.sh" events
bash "$d/run.sh" cheap ladder
bash "$d/run.sh" cheap modalities
bash "$d/run.sh" modality_slices
bash "$d/run.sh" pool
bash "$d/run.sh" compare_incumbent
bash "$d/run.sh" representation
bash "$d/run.sh" transport
bash "$d/run.sh" synthetic
bash "$d/run.sh" har
bash "$d/run.sh" economic
bash "$d/run.sh" risk_use
bash "$d/run.sh" verify
bash "$d/run.sh" audit_results
~~~

Primary target and method settings are in PROTOCOL.md, TARGET_REGISTER.csv, REPRESENTATION_CONFIG.json and the sealed transport, HAR, economic and null addenda. The numerical summaries are reproducible from the archived tapes as well. Preserved history from the initial ZIP and the earlier five reports is outside this new experiment budget. Never execute prospective runners to reproduce these results.
