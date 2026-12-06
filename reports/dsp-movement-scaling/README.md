# Which changes improve one-minute movement warnings?

**Several changes caught more observed moves in both periods at exactly the same alert workload. No change met the registered test for a reliable gain in both periods.** The most direct model change was the larger price-pattern tree with all 2,006,427 identified training rows. It caught **497 versus 483** moves in June–July and **962 versus 945** from August to the December 1 cutoff. It also issued **98 fewer verified no-crossing alarms**. Its seven-day paired interval was **−0.087 to +0.413 catches/day** pooled, with both period-specific intervals crossing zero. [Scorecard](evidence/scorecard.csv) · [Paired uncertainty](evidence/intervals.csv)

All arms had one alert at each of the **5,098 original fixed clocks**. The scorer evaluated the same 64,273 candidate contract-minutes, used the original minimum 60-second lead and five-minute forecast window, and counted each episode once. It reproduced the four published references at 1,126, 1,401, 1,428 and 1,448 catches. A verified no-crossing alarm means neither relevant reference bucket crossed in the warning horizon. Duplicate, late and uncertain alerts are counted separately. The median lower bound on lead time was **179 seconds** for the published price head, larger tree, separate windows, calibrated tree and older-forecast stack. All dates remain retrospective. [Protocol](PROTOCOL.md) · [Daily counts](evidence/daily.csv)

## 1. Training rows and tree size

Each table cell gives distinct catches in June–July and in August–December cutoff respectively. Small means 40 boosting rounds and 15 leaves. Large means 80 rounds and 31 leaves. All six fits per feature set use nested examples from the same training dates.

| Training rows | Distance, small | Distance, large | Price patterns, small | Price patterns, large |
|---|---:|---:|---:|---:|
| 180,000 | 478 / 923 | 474 / 884 | 483 / 945 | 475 / 942 |
| 600,000 | 473 / 914 | 485 / 919 | 494 / 955 | 485 / 956 |
| 2,006,427 | 477 / 919 | 490 / 921 | 474 / 947 | **497 / 962** |

The primary comparison of all rows versus 180,000 with the original price tree gave **−9 and +2** catches. The 600,000-row fit gave **+11 and +10**, alongside six more verified false alarms in total. The larger tree helped at full data, **+23 and +15** over the full-data small tree, and lowered verified false alarms in both periods. At 180,000 rows the same capacity increase hurt both periods. In the full-data large tree, price patterns added **+7 and +41** over the equally trained distance model. Compared with the published price model, the large tree’s pooled gain was **+48** on the other ten contracts and **−17** on BTC, ETH, SOL and XRP combined. [Every fit](evidence/fit-scaling.csv) · [Contract breakdown](evidence/slices.csv)

## 2–5. Volume, ranking, separate barriers and older forecasts

All comparisons below change one specified element against its named control. Alarm deltas are counts across both periods. At fixed workload the count of verified no-crossing alarms can rise or fall because the selected contracts change.

| Change and control | June–July catches | Aug–Dec catches | Change in verified no-crossing alarms |
|---|---:|---:|---:|
| Last-minute relative volume vs volume-availability flag only | 474 → 474 | 947 → 947 | 0 |
| Grouped ranking objective vs the same pointwise neural net | 499 → 491 | 942 → 965 | −30 |
| April contract calibration vs global calibration of the same tree | 474 → **505** | 947 → **958** | −27 |
| Separate current and reset-window estimates vs one price head | 474 → **500** | 947 → **954** | −64 |
| Older five-minute timing vs matched stack, one-minute delivery assumption | 485 → **501** | 937 → **945** | −89 |
| Older hour-risk forecast vs same stack | 485 → 494 | 937 → 933 | +47 |
| Older five-minute size forecast vs same stack | 485 → 499 | 937 → 905 | +39 |
| All three older forecasts vs matched stack, one-minute delay | 485 → **502** | 937 → **959** | −106 |
| All three older forecasts vs matched stack, two-minute delay sensitivity | 490 → **515** | 946 → **969** | −103 |

**Volume.** The registered volume input was usable on 63,810 of 64,273 outer candidates. The three prediction vectors were exactly identical for price alone, with the volume-availability flag, and with the relative-volume value added. This formulation supplied zero incremental gain. It is a test of trailing candle volume, with signed trades and order flow still separate. [Coverage](evidence/feature-support.csv)

**Ranking.** The grouped and pointwise networks used 101,973 complete training minutes and the same 1,135,532 labeled candidates. The grouped loss cut verified no-crossing alarms in both periods, but the improvement in catches came from the later period. Contract-specific calibration was the simpler successful comparison by observed catches. It gained **+31 and +11**, with a positive seven-day interval in the first period (**+0.213 to +0.803 catches/day**) and an interval crossing zero later (**−0.228 to +0.439**). Its aggregate catches improved while the four core contracts fell from **552 to 432**, so the result depends on which contracts matter to the user. Later verified no-crossing alarms rose from **1,309 to 1,314** under calibration. [Ranking fits](evidence/fit-ranking.csv) · [Uncertainty](evidence/intervals.csv)

**Separate crossing windows.** The two-head design gained **+26 and +7** overall. The current-window catch count moved **206 → 206** and **413 → 411**. The following-window count moved **268 → 294** and **534 → 543**. For interior current-window catches the changes were **123 → 130** and **290 → 282**. The observed benefit was in anticipating the reset window and supplies no repeatable improvement for current-window interior warnings. Structural time guards did not change the selected actions relative to the raw sum. [Window and distance counts](evidence/slices.csv)

**Earlier forecasts.** The original five-minute timing tree was the only older forecast that individually increased observed catches in both periods under both delivery assumptions. The three-output stack’s primary gain was **+17 and +22**, with a pooled seven-day interval of **−0.060 to +0.505 catches/day**. The two-minute sensitivity was the highest catch count in the study, **1,484**. It gained **+25 and +23** over its own stack control, with a positive pooled interval (**+0.011 to +0.522 catches/day**) but uncertain period-specific intervals and a pooled missing-outcome bound of **−677 to +761 catches**. The 1- and 2-minute delays are assumptions for a historical as-of join. The p80 hour-risk joins use the earlier-only April gate and archived monthly reference tree. The five-minute size arm uses archived outputs of the original fixed blend. None of the joins represents measured real-time issuance for these historical forecasts. [As-of coverage](evidence/legacy-support.csv) · [Outcome bounds](evidence/bounds.csv)

**Additional attribution controls.** Adding multiscale support flags produced **+14 and −13** over the full-data price tree. Numerical energy and envelopes produced **−12 and +17** over those flags. The same-clock median of other contracts’ latest admissible signed returns produced **+16 and −3** over the full-data price tree. Neither change improved both periods on its matched comparison. [Feature scores](evidence/scorecard.csv)

## Decision

Keep the published alert policy as the reference. For this historical task, the main candidates are the full-data larger tree, the split-window head and the older timing input. Contract calibration also deserves to be retained as a control, with the reduction in core-contract catches kept explicit. Treat the two-minute stack maximum as a sensitivity. There is no measured gain from the registered candle-volume feature and no both-period improvement over the matched pointwise ranking control. The evidence supports several changes in **observed** catches and false alarms; uncertainty about crossing times and temporal stability leaves their durable incremental value unresolved. [All paired bounds](evidence/bounds.csv) · [Runnable replay and archive](RECOVERY.md)
