# Future precision study

**None of the six tested designs met the prespecified requirements.** Continue descriptive measurement of the frozen size comparison. A new success claim would need a defensible decision-level use or a precision objective supported by the data. Extending the same test to a year did not resolve the roughly 0.012 bp historical effect in these simulations.

The quantity is the mean daily difference in five-minute move-size quantile loss between the incumbent and the frozen 75/25 blend, in basis points of forecasting loss. A 0.010 bp half-width was chosen to distinguish changes on the observed historical scale. It has no demonstrated capital or P&L interpretation. The earlier 0.50 bp criterion remains the separate historical standard.

## What was measured

The protocol was written and hashed at 16:58:18 UTC on December 2 before opening the planning score table. All **183** UTC dates from June 1 through November 30 contributed to the noise estimate. Their sample daily SD was **0.010039 bp**, with 0.009456 in June–July and 0.010353 in August–November. Their mean was 0.012006 bp. These dates were exposed during selection. The simulation inputs were the historical SD and fixed, prespecified planted effects. The prospective ledgers supplied no losses, gains, P&L, or selection inputs. [Protocol](PROTOCOL.md) · [Study inputs, hashes and calibration](results.json)

The reference retains the frozen critical value of 6.79905797 times the sample **daily** SD. Its 180- and 365-day rows show a hypothetical transfer of that rule. The alternative uses a calibrated fixed-width interval around the mean of daily paired gains. For each duration its margin comes from the largest eligible absolute null mean observed across the six calibration scenarios, enlarged by 15%. Independent simulations tested both tails and issuance eligibility. The exercise commits no future trial or alpha. Slot 23's provisional one-primary ceiling is 0.00002264493; a different slot requires recalculation before any future registration.

| Days | Alternative half-width, bp | Reference median margin in independent Gaussian case, bp | Eligible under informative outages | Alternative worst null upper bound | Reference worst null upper bound |
|---:|---:|---:|---:|---:|---:|
| 57 | 0.07506 | 0.06786 | 84.13% | 0.00001441 | 0.00003362 |
| 180 | 0.04450 | 0.06813 | 58.07% | 0.00002087 | 0.00002087 |
| 365 | 0.03501 | 0.06820 | 33.34% | 0.00003636 | 0.00003636 |

The alternative missed the precision target at every duration. Neither method met the 90% calendar eligibility requirement in the outage scenario. There, omitting 13 difficult pairs per contract on hard days satisfies the 95% row requirement within each such day and biases the observed day's mean upward by 0.2708 historical SD. A further 1% chance of losing a whole hard day makes that calendar ineligible. In a one-year calendar **200,017 of 600,000** worlds qualified. Positive gains, negative gains and failure to collect a date are different outcomes. The other five scenarios model complete coverage, an optimistic operating assumption.

## Power and numerical resolution

For the alternative, the table gives the **range of unconditional positive detection probabilities** over all six scenarios. Ineligible worlds do not count as detections.

| Planted gain, bp of loss | 57 days | 180 days | 365 days |
|---:|---:|---:|---:|
| 0.005 | 0–0.00017% | 0–0.00017% | 0–0.00033% |
| 0.012 | 0–0.00017% | 0–0.0095% | 0–0.0153% |
| 0.050 | 0–3.38% | 57.96–100% | 33.34–100% |
| 0.500 | 84.13–100% | 58.07–100% | 33.34–100% |

At 365 days the largest alternative count for +0.012 bp was **92/600,000** under highly persistent, doubled-scale Gaussian noise (pointwise exact 95% interval 0.0124–0.0188%). All other scenarios recorded zero detections at that shift. For +0.050 bp, conditional power among eligible one-year calendars was 99.06–100%, but the outage case limited unconditional power to 33.34%. At +0.012 bp the reference recorded at most 83/600,000 positive detections at 57 days and zero in all scenarios at the two longer durations. A longer calendar usually leaves its SD-based margin substantial while reducing fluctuations of its sample mean.

Each scenario contributed **300,000 calibration and 600,000 independently seeded validation worlds**. Bounds on false rejection use exact binomial inversion and simultaneous 95% coverage across 72 conditional and unconditional null-rate bounds. The alternative recorded zero two-sided null exclusions in every validation scenario. At 365 days the upper bound conditional on surviving outages was nevertheless 0.00003636. At this confidence and alpha, even zero false rejections requires 321,146 eligible independent worlds. Its one-year conditional rate remains numerically unresolved. The reference had seven two-sided null exclusions among 600,000 highly persistent doubled-scale worlds at 57 days. Its upper bound also exceeded the **proposed future** allocation. These checks do not revise either current study's frozen rules or earlier simulation results. [All 180 validation rows with counts, rates and intervals](validation.csv)

All tests concern these six specified data-generating processes. History-based scale may shift beyond the simulated twofold stress. Tail risk, regime lengths, per-instrument outages and dependence between missing predictions and gains could be more severe. Paired common rows do not resolve informative selection. The simulation method is motivated by finite-sample inference under a specified family of data-generating processes; independent validation and simultaneous Monte Carlo bounds quantify uncertainty for those cases. [Dufour's primary paper](https://doi.org/10.1016/j.jeconom.2005.06.007) · [NIST exact binomial limits](https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm)

## Reproduction

From the checkout root, use the existing scientific Python environment. The protocol receipt in this directory captures the fingerprint taken before the planning query. An existing installation already has the matching receipt in the separate runtime output directory. In a clean checkout, copy the supplied receipt there first. Both programs use the archived pre-study input named in the protocol.

```bash
repo_dir=reports/dsp-measurement-2026-12-02/design
work_dir=.runtime/dsp-v3/measurement-20261202/design
py=.runtime/dsp-v3/full-history/cuda-venv/bin/python
mkdir -p "$work_dir"
cp -n "$repo_dir/protocol.sha256" "$work_dir/protocol.sha256"
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$py" -B "$repo_dir/simulate.py"
"$py" -B "$repo_dir/verify.py"
```

Independent checks reconstructed the planning SD, all 72 null upper limits, coordinatewise monotonicity of positive and negative detections by shift, and 60 Gaussian positive-rejection probabilities against the AR sample-mean and noncentral-t laws. The smallest binomial consistency p-value was 0.0300, above the verifier’s diagnostic cutoff of 0.01/60. Calibration and validation share no random-number seed. Outputs do not depend on GPU, live feeds or frozen-bundle writes. The runtime wall-time field varies across reproductions. [Simulator](simulate.py) · [Independent checks](verify.py) · [Verification receipt](verification.json)
