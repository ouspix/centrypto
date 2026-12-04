# Reproduce the historical closeout

Use the original Centrypto-Recovery checkout and CPython environment. Root is /srv/centrypto-checkpoint, on the F: WSL virtual disk. Existing archive and report vintages remain under .runtime/dsp-v3 and reports. The accepted new runtime is .runtime/dsp-v3/program-closeout. A copy is on **G:\Backup\Centrypto-DSP-closeout-20261204**.

First restore the older inputs and fitted checkpoints using the [two previous recovery guides](../dsp-program-continuation/RECOVERY.md). Then verify SHA256SUMS in the new backup and extract report.tar and runtime.tar from the new folder into the checkout root. The accepted archive tar contains native Binance ZIP files and checksums, retrieval receipts, official FOMC archive pages, all opportunity rows and every compact score. The two stress tapes are explicitly prefixed as hypothetical in their kind field. They do not appear in the model inputs or trade tape. Each archive member digest is in [the artifact manifest](ARTIFACTS.json).

Use the prior env receipt [in the parent report](../dsp-program-continuation/CONTEXT.json). All tests run on CPU. Execute from the root with a compatible PYTHON_BIN if you do not have the original environment path.

~~~bash
d=reports/dsp-program-closeout
# Needed only if rebuilding raw sources. The backup has both source sets.
bash "$d/run.sh" download
bash "$d/run.sh" audio

bash "$d/run.sh" venue
bash "$d/run.sh" overlap
bash "$d/run.sh" witness_tape
bash "$d/run.sh" atlas
bash "$d/run.sh" ssl_gate
bash "$d/run.sh" verify
~~~

For an offline check with the existing accepted tapes, run verify. There is no need to redownload the market archive or the public conference pages. Raw provider revisions produce different manifests and must be treated as a new data version. The report preserves negative results and protocol gates for the historical final status.
