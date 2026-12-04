# Reproduce the Binance parity replay

Run from the Centrypto checkout in WSL **Centrypto-Recovery**, at `/srv/centrypto-checkpoint`. The WSL disk is on **F:**. The new runtime directory is `.runtime/dsp-v3/binance-parity/`. Its checked second copy is on **G:\Backup\Centrypto-DSP-binance-parity-20261204**.

1. Restore the locked Hyperliquid inputs, forecast tape and four original Binance donor histories using the [closeout recovery guide](../dsp-program-closeout/RECOVERY.md) and its linked earlier guides.
2. Compare the SHA-256 from the [artifact manifest](ARTIFACTS.json) with the backup and extract the archive from the checkout root. The archive members have repository-relative paths.
3. Run the runner and verifier in the recorded CPU environment. The restored runtime includes the 80 additional provider archives, their checksum files and the retrieval receipt. If recovering without this particular backup, supply the already sealed earlier inputs, then add `--fetch` to recreate the additional Binance source directory. Verify provider digests against [the captured source receipt](evidence/donor-files.csv). Treat revised inputs as a new data version.

~~~bash
sha256sum /mnt/g/Backup/Centrypto-DSP-binance-parity-20261204/runtime.tar
tar -xf /mnt/g/Backup/Centrypto-DSP-binance-parity-20261204/runtime.tar
bash reports/dsp-binance-parity/run.sh
~~~

`outcome-comparison.parquet` contains one row per mature forecast with original probabilities and labels for each scenario. `proxy-minutes.parquet` records the assumed OHLC, UTC Unix milliseconds, prior anchor minute and the aggregate conflict flag. All executable results use CPU and historical files. The archive manifest identifies each member by byte count and hash.

## Follow-up experiments

The complete follow-up runtime is in `.runtime/dsp-v3/binance-parity-followup/`. Its verified copy on **G:\Backup\Centrypto-DSP-binance-parity-followup-20261204** includes the derived outcome arrays, original-procedure intrabar predictions, the April gate, full cash curves, venue opportunity forecasts, monthly folds and pseudo-market refits. It also supplies the frozen December 1 tabular inputs used to reproduce the intrabar fits. Restore the earlier archives and the original parity runtime above first. The historical continuation recovery procedure restores the HAR addendum separately.

~~~bash
sha256sum /mnt/g/Backup/Centrypto-DSP-binance-parity-followup-20261204/runtime.tar
tar -xf /mnt/g/Backup/Centrypto-DSP-binance-parity-followup-20261204/runtime.tar
bash reports/dsp-binance-parity/run-followup.sh
~~~

Compare the outer archive digest with [the follow-up manifest](FOLLOWUP_ARTIFACTS.json). For verification without refitting, run `.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-binance-parity/followup_verify.py` from the restored checkout. It checks outcome immutability, daily aggregation, cash, the April gate and native venue validation. Commands need no market feed.
