# Desk proposal feasibility and five-minute move-size learning curve

**December 4, 2026. Keep the frozen 75/25 move-size forecast and keep the registered shadow study running.** The next take-or-pass study has a concrete design, but the inspected proposal journal yields only five four-hour candidates and establishes zero condition-verified entries. More distinct training dates at a fixed compute budget did not improve the tested recurrent forecast. [Proposal protocol](PROPOSAL_PROTOCOL.md) · [Learning protocol](LEARNING_PROTOCOL.json) · [Shadow check](evidence/shadow-health.json)

## Proposal take or pass

| Outcome-blind census, November 5 through December 3 UTC | Count |
|---|---:|
| Live lead proposal revisions | 4,535 |
| Distinct valid idea keys | 2,450 |
| Lead comparison records | 2,189 |
| Comparisons explicitly preferring cash | 2,107 |
| Candidate revisions with recorded terms and entry-condition text | 24 |
| Distinct candidates pending entry-condition verification | 13 |
| Four-hour candidates | 5 takes, 0 passes |
| Candidates with conditions verified from decision-time evidence | 0 of 13 |

A candidate has an explicit take or pass on a registered perpetual with recorded side, quantity, entry limit and expiry, stop, target, holding time and verbatim entry condition. The return-blind census found 13 such ideas. The journal supplied no replay adjudication for their additional entry conditions. All 13 remain unresolved for execution. It links repeated versions by book and canonical idea key. The 4-hour discretionary cohort ties the 2-hour cohort in count and spans more dates (four versus three). Eleven of the 13 ideas had no same-shift, same-contract and same-side comparison match. Of the two matches, one agreed with the journal choice and one conflicted. Cash selections are comparison decisions. They cannot supply the missing size and exit terms for declined proposals. [Census and exclusion funnel](evidence/journal-feasibility.json) · [All cohorts](evidence/journal-cohorts.csv)

Four hours is the candidate holding horizon for one paired study if the intake becomes viable. Commit original desk terms and choice, send a single redacted snapshot to the same frozen read-only reviewer twice, and value all five policies on a common execution tape. Both reviewers see trailing volatility and spread. Only the assisted reviewer sees the one-hour DSP forecast. Their paired after-cost difference measures the forecast’s contribution. The blind control skips a frozen random fraction of original takes. The primary metric is after-cost gain per original opportunity, including zero on passes and uncertainty on differential decisions with missing valuations. Record profitable trades the reviewer passed, avoided losses, and results with one more minute of delay. Neither reviewer acceptance nor expected disagreement can be estimated from the census. The design calls for an outcome-blind feasibility gate before any registration or prospective capture. [Full design and valuation states](PROPOSAL_PROTOCOL.md) · [Scoring implementation](score_proposals.py)


### December 6 archive coverage check

**The current archive supports a partial execution replay. The desk utility study remains at the design stage.** One of the five four-hour candidates had a timely native Hyperliquid depth snapshot at all three clocks. The same candidate accounts for the single match at each clock. Zero of the five had an exact sizing receipt linked by the proposal revision time. All five were recorded as takes. [Coverage receipt](evidence/archive-coverage.json)

| Evidence in the current archive | Four-hour candidates |
|---|---:|
| Native depth at decision time | 1 of 5 |
| Native depth at decision plus 60 seconds | 1 of 5 |
| Native depth at decision plus 120 seconds | 1 of 5 |
| Exact contemporaneous linked sizing receipt | 0 of 5 |

The read-only check used the hashed candidate ledger and the later of journal creation and proposal update for the decision clock. A depth match required the same contract, a native book event at most 10 seconds old, and receipt by the relevant clock. The 10-second screen measures archive coverage. A sizing match required a host receipt cited by the proposal in the same book and shift with matching instrument, side, quantity, entry limit and stop. No price levels, exit paths or returns were scored. A depth snapshot provides a source for checking executable price and visible size. Other entry conditions still need their own evidence.

The next feasibility check is to collect a larger set of actual take and pass records with their committed terms, clause-specific decision-time evidence, and receipt-timestamped execution data. Measure complete proposals and priced reviewer disagreements before opening the paired desk study. The frozen size forecast and the separate registered study retain their existing research decisions. [Launch criteria](PROPOSAL_PROTOCOL.md#3-evaluation-and-launch-decision)

## Five-minute move-size learning curve

We refit the archived causal antialiased GRU on trailing 28-, 56- and 112-day spans with the same four epochs and 6,144 sampled origins per epoch, the same two seeds, and the same earlier development dates within each fold. The exact original network and joint quantile heads were reused. The archived normalization and volatility scale were shared across arms. Each model saw 29, 57 or 113 distinct UTC calendar dates including two partial boundary dates. The number of optimizer updates was fixed. Each refitted GRU formed a 25% blend with the same frozen original base forecast. The strongest comparator was the earlier 75/25 frozen filtered-GRU blend. [All fits](evidence/fits.csv) · [Training and development losses](evidence/epochs.csv) · [Frozen-source and input digests](LEARNING_SEAL.json)

Gains in equal-day p50/p80/p95 pinball are in bp. Positive favors the refit over the frozen 75/25 incumbent. The pooled intervals use seven-day paired calendar blocks synchronized across coins within each outer month.

| Historical evaluation | Common outcomes | 28 days | 56 days | 112 days |
|---|---:|---:|---:|---:|
| June 2026 | 109,418 | −0.00988 | −0.01486 | −0.01135 |
| September 2026 | 112,430 | −0.02736 | −0.02633 | −0.02633 |
| November 2026 | 113,986 | −0.01831 | −0.01707 | −0.02150 |
| **Pooled, 90 UTC dates** | **335,834** | **−0.01852** | **−0.01942** | **−0.01973** |
| Pooled, high trailing volatility | 92,088 | −0.03442 | −0.03484 | −0.03628 |

The 112-day blend lost **0.01973 bp** against the frozen incumbent (seven-day interval **−0.02352 to −0.01625**) and **0.00121 bp** against the 28-day blend (**−0.00188 to −0.00056**). The 112-day blend beat the 28-day blend only in September, by 0.00103 bp with an interval crossing zero. Each seed lost in the pooled comparison to the incumbent. Pooled p80 coverage was 79.02% for the frozen reference and 78.93% for the 112-day blend. In high volatility it was 79.80% and 80.55%, respectively, while that refit still lost on pinball. The independent score reconstruction passed, including reproduction of the original +0.011712 and +0.012174 bp gains against its older base model. The recorded replay took 74 seconds on the RTX 4080 with approximately 634 MiB of peak PyTorch allocation. [Scores, intervals and all calibration figures](evidence/scores.csv) · [Separate seeds](evidence/seed-comparisons.csv) · [Updated regression and replay results](evidence/review-verification.txt) · [Run record](evidence/run.json)

The study tests adding labeled dates at fixed compute in this specific fit procedure on previously examined native Hyperliquid outcomes. Predictions are scored where the original target tape establishes the outcome. It leaves calendar gaps, larger compute budgets and larger architectures outside this result. The duration gate failed. Preserve the incumbent and stop this capacity branch. Mamba and event pretraining remain deferred, with the original negative results intact.

## Sealed study

The conditional-intelligence recorder was active and enabled at the December 4 check, with no systemd restarts and all 42 subscriptions acknowledged after an internally handled WebSocket reset. Six registered files matched their recorded hashes. The scheduled scoring window remains December 6 at 01:00 Paris time through January 31, 2027 at 01:00 Paris time. The check used health metadata, with prospective outcomes left sealed. Keep the original January decision rules and preserve the low-support risk for leadership. [Service health receipt](evidence/shadow-health.json) · [Original protocol](../dsp-conditional-intelligence/PROTOCOL.md)

## Reproduction

From the repository root with the archived tapes in place, use the existing Python 3.12 environment. The commands write to a new run directory. The journal check requires the local checkpoint's PostgreSQL configuration and reads a repeatable, read-only snapshot of the fixed date interval.

```bash
PY=.runtime/dsp-v3/full-history/cuda-venv/bin/python
OUT=.runtime/dsp-v3/proposal-review/reproduction
CUBLAS_WORKSPACE_CONFIG=:4096:8 "$PY" -B reports/dsp-proposal-review/learning_curve.py --out "$OUT/learning"
"$PY" -B reports/dsp-proposal-review/verify.py --out "$OUT/learning"
"$PY" -B reports/dsp-proposal-review/journal_audit.py --out "$OUT/journal"
```

The proposed reviewer has no armed registration or outcome tape. The revised census retains the original entry text, digest and unresolved status for each candidate in its runtime output. When a separately registered tape exists, the scorer accepts frozen choices and explicit valuation states. `score_proposals.py --help` describes its command. The fixtures in `verify.py` test accounting only.

The per-opportunity tape, all seeds' checkpoints, daily gains, anonymized census keys and exact archived inputs are in the verified G-drive archive. [Recovery commands](RECOVERY.md) · [Artifact manifest](ARTIFACTS.json)
