# Which signed warnings are worth issuing?

At April's half-volume cutoff, the network issued **2,484 of 5,098 warnings** and retained **341 of 484** verified correct calls. That is **70.5%** of the benchmark's hits on **48.7%** of its workload. An outcome-blind hash kept **245** hits with exactly the same number of alerts in each period. At least **101** selected warnings had two full minutes of lead and **47** had three.

The joint tree issued 2,737 warnings at its April half-volume cutoff and got 273 joint calls right. The network led in both original periods at two minutes. Its verified count led by +11 early and +22 later. The corresponding bounds from the available outcomes were +9 to +26 and +6 to +54 calls.

## Original schedule and lead time

A correct call has the first eligible coin, the right side, and enough lead. The same first coin must win at every lead requirement. Every interval in the table runs from guaranteed correct calls to calls that could be correct with the remaining native time and outcome uncertainty. A one-minute candle around a cutoff can leave lead uncertain even when it establishes the winner and direction. Bounds for individual intervals can overlap.

| Policy | Scheduled | Issued | ≥60 s | ≥90 s | ≥120 s | ≥180 s | Verified correct / issued at ≥60 s | Verified correct suppressed at ≥60 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Network joint score | 5,098 | 1,307 (25.6%) | 220–225 | 147–152 | 64–117 | 27–59 | 16.8% | 264 |
| Network joint score | 5,098 | 2,484 (48.7%) | 341–351 | 230–240 | 101–180 | 47–96 | 13.7% | 143 |
| Network joint score | 5,098 | 3,743 (73.4%) | 434–444 | 293–303 | 130–225 | 62–114 | 11.6% | 50 |
| Network joint score | 5,098 | 5,098 (100.0%) | 484–494 | 332–342 | 155–254 | 70–128 | 9.5% | 0 |
| Incumbent with side head | 5,098 | 2,225 (43.6%) | 192–197 | 134–137 | 66–101 | 33–48 | 8.6% | 232 |
| Joint tree | 5,098 | 2,737 (53.7%) | 273–282 | 167–174 | 68–118 | 30–52 | 10.0% | 177 |
| Network action score | 5,098 | 2,385 (46.8%) | 151–151 | 96–96 | 44–67 | 18–23 | 6.3% | 333 |

![Correct warnings retained as issuance falls](evidence/retained-warnings.png)

The forced replay reproduced 484 network, 424 incumbent and 450 joint-tree hits on exactly 5,098 original decision clocks. The 3,037-clock recovery extract contributed 64 correct network calls at 60–<90 s, 29 at 90–<120 s and 74 at ≥120 s. Across all scheduled clocks the corresponding counts are 152–153 at 60–<90 s, 87–182 at 90–<120 s, 155–254 at ≥120 s. Some otherwise verified hits have lead intervals that cross a band boundary. The original slot-level benchmark is preserved in the scorecard.

The same-workload hash kept 81 verified two-minute warnings and 40 three-minute warnings. In June–July the score gate guaranteed 35 two-minute warnings and the hash kept 39. In the later period the counts were 66 and 42. A gain in two-minute warnings over withholding by hash was thus pooled and concentrated in the later period.

| Period | Network issued | Joint tree issued | Verified ≥60 s, network / tree | Verified ≥120 s, network / tree | Verified ≥180 s, network / tree |
|---|---:|---:|---:|---:|---:|
| June–July | 875 | 946 | 119 / 102 | 35 / 24 | 12 / 9 |
| August–December 1 | 1,609 | 1,791 | 222 / 171 | 66 / 44 | 35 / 21 |

## What drives the gain

The confidence gate uses the highest probability of a particular coin and side. The action-only gate uses the total probability that any coin will have an actionable move. At the half-volume setting that rule gave 151 correct signed calls on 2,385 alerts. Its selected decisions included 1,085 verified too-soon races. The average network joint score was 10.74% on all original clocks, with a recovered hit rate of 9.49% and an upper bound of 9.69%. Fit-period tree calibrations underestimated later correctness, averaging 3.51% for the incumbent and 3.41% for the joint tree. The reliability tables include empty and too-soon clocks and bound the unknown outcomes.

At the half-volume setting, swapping the network direction head for the tree head on the same network-selected coins reduced 341 verified calls to 329. Swapping the tree head for the network head on the same joint-tree coins raised its 273 to 280. Selecting the network coin on first-coin probability alone gave 342 calls on the network's fixed issuance mask. Its original joint pick gave 341. The joint tree moved from 273 to 269. The number of correct two-minute warnings and the paired comparisons for each of these changes are in the scorecards. Selection counts and hits for all 14 contracts are linked below.

The incumbent's either-direction measure remains a separate target. It can credit a later coin that moves within the window, while a signed first-coin warning requires the first eligible move. The separate ledger counts its distinct catches under each threshold.

## Transfer to disjoint clocks on familiar dates

The plan locked 1,472 separate clocks on the same 184 dates before replaying their outcomes. Their evaluation windows and incoming rearm reference buckets cannot overlap the first panel's evaluation windows. There were 49,671 linked native contract windows across all eligible competitors. Trade retrieval supplied 31,995 admissible amendments, including 31,411 exact first crossings. Native race evidence established 720 actionable winners (720 with a known direction), 226 empty decisions and 491 decisions with a proved too-soon move. The race or its actionable lead remained uncertain on 35 clocks.

The late public block archive returned complete responses for 43 of 281 requests. The historical recorder provided 587,820 native trades for validation. The retained ledger includes unsupported windows and distinguishes them from native windows with verified outcomes.

| Policy at April half-volume threshold | Scheduled | Issued | ≥60 s | ≥90 s | ≥120 s | ≥180 s | Verified correct / issued at ≥60 s | Verified correct suppressed at ≥60 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Network joint score | 1,472 | 701 (47.6%) | 95–100 | 70–74 | 55–57 | 21–22 | 13.6% | 49 |
| Incumbent with side head | 1,472 | 655 (44.5%) | 59–64 | 45–50 | 34–36 | 14–15 | 9.0% | 60 |
| Joint tree | 1,472 | 806 (54.8%) | 79–81 | 58–60 | 40–42 | 17–18 | 9.8% | 55 |

The transfer panel gave the network 95 verified signed hits versus 79 for the joint tree. At two minutes the network's verified gain was +3 early and +12 later. The corresponding identification bounds were +3 to +3 and +11 to +13 calls. These dates have been used in prior research. The transfer measures sensitivity to clock selection on familiar dates.

The paired seven-day interval for the network's two-minute gain on the transfer clocks was -0.82 to +2.05 per 100 scheduled decisions in June–July and -0.10 to +2.54 later. Those sampling intervals measure date-to-date variation separately from the identification bounds.

At the tested workload, a follow-up can isolate the two proposed mechanisms. One matched comparison should disturb the ordering of the 16-minute path while preserving recent returns and aggregate activity. A separate comparison should remove peer information while holding the same contract's price history, opportunity set, availability and fitting schedule fixed. The score gain measures warning quality. Economic value would require its own evaluation.

## Reproducibility

The 146,180-parameter network and both saved task-matched heads reproduced the archived candidate predictions. The archived incumbent predictions and pre-April fitting data reconstructed its original outputs bit-for-bit on all 64,273 candidate rows. The no-action probability recovered from eligible coin probabilities matched direct checkpoint inference within 0.00000022. The April schedule had 833 eligible decisions. SHA-256 receipts cover the checkpoints, native inputs, selected keys and thresholds.

- [Sealed protocol](PROTOCOL.md) · [Runnable replay and archive](RECOVERY.md)
- [Original scorecard](evidence/outer-scorecard.csv) · [Transfer scorecard](evidence/transfer-scorecard.csv) · [April thresholds](evidence/thresholds.csv)
- [Original paired intervals and bounds](evidence/outer-paired.csv) · [Transfer paired intervals and bounds](evidence/transfer-paired.csv)
- [Original per-clock warnings](evidence/outer-warnings.csv.gz) · [Transfer per-clock warnings](evidence/transfer-warnings.csv.gz) · [Transfer window coverage](evidence/transfer-coverage.csv)
- [Original per-contract results](evidence/outer-per-contract.csv) · [Transfer per-contract results](evidence/transfer-per-contract.csv) · [Incumbent either-direction results](evidence/outer-incumbent-either-direction.csv)
- [Original calibration and April bins](evidence/outer-reliability.csv) · [Transfer calibration bins](evidence/transfer-reliability.csv)
