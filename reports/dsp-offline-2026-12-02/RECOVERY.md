# Recover and repeat the historical investigation

The working tree is in WSL distribution **Centrypto-Recovery**, at **/srv/centrypto-checkpoint**. Its virtual disk is **F:\WSL\Centrypto-Recovery\ext4.vhdx**. New predictions, model bundles, opportunity ledgers, archived market replies, valuation curves and retirement records live under **.runtime/dsp-v3/offline-20261202/**. The historical market event cutoff is December 1, 2026 at 07:40 UTC. Retrieval and shutdown clocks on December 2 are recorded separately.

A second copy is on **G:\Backup\Centrypto-DSP-offline-20261202**. The input archive contains the frozen data, archived forecasts for the historical economic controls and the original source-calibration files. The output archive contains the derived tapes and model bundles, frozen service records, case-specific raw evidence and numerical results. The manifests include member-level SHA-256 digests and the archive digest. Package verification reads every file back from G: and validates hard links against their original members. [Input archive receipt](evidence/inputs-backup.json) · [Output archive receipt](evidence/outputs-backup.json)

## Restore

Use a separate local checkout of the original Git revision below. The adjacent report archive on G: supplies the new report, code, tests and receipts. Extract into a clean checkout. The paths in both data archives are repository-relative. Restoring to a clean checkout keeps existing experiment records separate. The commands require access to the named backup drive. The public Git revision alone contains only part of the evidence.

~~~bash
git clone https://github.com/ouspix/centrypto.git centrypto-historical-restore
cd centrypto-historical-restore
git checkout --detach 634a9e204e6c2472fc2b4124a673767bf3cbbbd9
backup=/mnt/g/Backup/Centrypto-DSP-offline-20261202
(cd "$backup" && sha256sum -c SHA256SUMS)
tar -xf "$backup/report.tar"
d=reports/dsp-offline-2026-12-02
python3 "$d/replay/backup.py" inputs --verify --dest "$backup"
python3 "$d/replay/backup.py" outputs --verify --dest "$backup"
tar -xf "$backup/inputs.tar"
tar -xf "$backup/outputs.tar"
~~~

The original environment uses CPython 3.12.3 on x86-64 Linux. The recovery copy can use a CPU virtual environment. The data audits, inference, fit, scoring and repricing read local files. Public-provider downloads and database access were required only for the original source recovery.

~~~bash
python3.12 -m venv .historical-venv
.historical-venv/bin/python -m pip install -r "$d/replay/requirements.txt"
export PYTHON_BIN="$PWD/.historical-venv/bin/python"
"$PYTHON_BIN" "$d/data/freeze_inputs.py" --verify
bash "$d/offline.sh" tests
bash "$d/offline.sh" economics
bash "$d/offline.sh" walk
bash "$d/offline.sh" score
~~~

For a quicker check of an existing fit, run **bash reports/dsp-offline-2026-12-02/offline.sh forecast --month 2026-11**. This path computes probabilities from the historical feature arrays and stored November model, then compares them to the published probabilities. Add **--write-forecasts /path/to/output** to save forecast-only rows. The fit command also emits the full scheduled ledger with abstentions, cutoffs, target maturity, source readiness and first-gap position. Scoring writes observation-level losses and calendar-block diagnostics in the runtime scoring directory. Compact tables live alongside the report. [Sealed experiment](direction/PROTOCOL.md) · [Scoring commands](scoring/METHOD.md) · [Historical evidence and source gaps](data/README.md)
