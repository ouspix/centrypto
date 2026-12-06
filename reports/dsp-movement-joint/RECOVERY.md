# Reproduce the joint warning comparison

Run from the repository root in the recovery WSL checkout. The command checks the sealed protocol and 50 historical input digests before fitting, then rebuilds the native races, the 16-minute inputs, the two trained trees and the neural network. It saves results in `.runtime/dsp-v3/movement-joint/`. The tested environment used Python 3.12, PyTorch 2.7.1+cu128, scikit-learn 1.8.0 and an RTX 4080. Override the Python executable with `CENTRYPTO_DSP_PYTHON` if needed.

~~~bash
bash reports/dsp-movement-joint/run.sh
~~~

The second copy is on **G:\Backup\Centrypto-DSP-movement-joint-20261206\runtime.tar.gz**. The archive includes the network checkpoint, fitted trees, training normalization, all per-candidate outer predictions, all selected alerts and possible outcomes, daily and per-contract evidence, and the six registered upstream frame and price-matrix scratch files. The split-specific expanded input arrays rebuild from the native inputs. The alert ledger stores UTC milliseconds and roster index. Use the roster map to recover the permanent contract name. [Archive and member digests](ARTIFACTS.json) · [Roster map](evidence/roster.csv)

To restore into a fresh recovery checkout, verify the archive on G and extract. The following extraction protects any pre-existing files. Restore other required upstream data using the linked recovery instructions, then run the input verifier. The older archive chains include the native minute history, corrected clock ledger, frozen tree score tape and original event catalog. [Scaling archive](../dsp-movement-scaling/RECOVERY.md) · [Exact-clock archive](../dsp-movement-trade-clock/RECOVERY.md) · [Precursor archives](../dsp-movement-precursors/RECOVERY.md)

~~~bash
folder=/mnt/g/Backup/Centrypto-DSP-movement-joint-20261206
(cd "$folder" && sha256sum -c SHA256SUMS)
tar --keep-old-files -xzf "$folder/runtime.tar.gz"
.runtime/dsp-v3/full-history/cuda-venv/bin/python reports/dsp-movement-joint/verify_inputs.py
~~~

To inspect the stored alerts without fitting, load `.runtime/dsp-v3/movement-joint/alerts.parquet`. Filter on `arm` and `stage`. Each arm has one row per scheduled decision. The columns `asset` and `pred_up` are the issued choice. `winner` is the identified eligible winner (0–13), a verified non-actionable race (14), or unresolved (−1). `side` is the verified winning direction, or −1. `joint_hit` counts a proved correct joint warning. `could_hit` also allows outcomes consistent with incomplete evidence. `status` retains the earlier any-crossing evaluation.
