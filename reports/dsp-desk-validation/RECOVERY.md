# Desk-validation recovery and reproduction

Use the **Centrypto-Recovery** WSL checkout at `/srv/centrypto-checkpoint`. The [native-audit recovery guide](../dsp-native-audit/RECOVERY.md) restores the original archived tapes. This continuation verified the needed inherited per-opportunity tapes against their existing archive member digests before using them. The original host and market gateways are unnecessary for reproduction. [Input hashes](INPUTS.json)

Results are under `.runtime/dsp-v3/dsp-desk-validation/`. The verified G: copy is **G:\Backup\Centrypto-DSP-desk-validation-20261204** and includes all candidate/fallback risk quantiles, the capacity choices, alert adjudication, per-episode data, and the 15-minute forecasts and probability comparisons. [Output digest and member hashes](ARTIFACTS.json)

~~~bash
sha256sum /mnt/g/Backup/Centrypto-DSP-desk-validation-20261204/runtime.tar
tar -xf /mnt/g/Backup/Centrypto-DSP-desk-validation-20261204/runtime.tar
bash reports/dsp-desk-validation/run.sh
~~~

Compare the outer SHA-256 with the manifest before extraction. `run.sh` reconstructs the archived A fit and matches its original forecast quantiles, then fits the two named controls. It reconstructs the April timing scores, reuses the saved outer forecasts, and writes separate adjudication files. It also applies chronological 15-minute calibration and regenerates the corrected estimand intervals. The established scientific packages in the prior CUDA virtual environment suffice. All computations run on CPU and need no live market feed. To check a restored runtime without refitting, run `.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-desk-validation/verify_desk.py`.
