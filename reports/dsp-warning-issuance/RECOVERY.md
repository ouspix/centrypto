# Reproduce the historical issuance study

Restore the source vintages using the [joint model archive](../dsp-movement-joint/RECOVERY.md), [corrected benchmark archive](../dsp-joint-clock/RECOVERY.md), [tree scaling archive](../dsp-movement-scaling/RECOVERY.md), and [precursor archives](../dsp-movement-precursors/RECOVERY.md). The historical minute archive and other upstream dependencies are listed in those guides. The original model and outcome input files have checked SHA-256 receipts. The scaling tree was reconstructed from its historical fit after a bitwise check against all saved original candidates. The verified reconstructed checkpoint is in the new archive.

The new archive is on **G:\Backup\Centrypto-DSP-warning-issuance-20261206\runtime.tar.gz**. Restore from the repository root in a fresh checkout. The extraction command protects existing files. [Archive and individual member digests](ARTIFACTS.json)

~~~bash
archive=/mnt/g/Backup/Centrypto-DSP-warning-issuance-20261206
(cd "$archive" && sha256sum -c SHA256SUMS)
tar --keep-old-files -xzf "$archive/runtime.tar.gz"
bash reports/dsp-warning-issuance/run.sh
~~~

The default command executes checkpoint inference, refits April's two confidence calibrations, confirms the frozen clock and threshold receipts, and verifies both scorecards from the archived outcomes. Use the same PyTorch and scikit-learn environment recorded in the upstream model study and the earlier plotting environment. Override the Python executables with `CENTRYPTO_DSP_PYTHON` and `CENTRYPTO_PLOT_PYTHON`. The probabilities reproduced bit-for-bit on the original environment's GPU. Small platform-dependent rounding differences may prevent a regenerated transfer seal from matching, in which case use the archived predictions with `score.py` and `verify.py` directly.

`bash reports/dsp-warning-issuance/run.sh --reconcile` also rebuilds the transfer outcome ledger from the restored archive's native fills and verification receipts. `--fetch` queries new copies of historical data available from the public archives and the historical recorder using its existing read-only connection. The retrieval date, completeness and limits can change a new source vintage. The study's time ranges and native market cutoff stay fixed.

`.runtime/dsp-v3/warning-issuance` holds the candidate scores, per-clock ledgers, all issue/withhold masks, matched hash masks, recovery receipts, native source traces, verified windows and generated tables. The compact exports contain one row per model and decision, including clock, first winner, side, feasible lead intervals, scores and issuance at each workload threshold. The verification code covers original benchmark identities, independent lock hashes, lead timing, inter-coin ordering and paired bounds.
