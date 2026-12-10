# Did two-sided volatility brackets beat cash?

Cash finished ahead of both confidence cutoffs in both historical periods on trades with verifiable outcomes. At 2.5 bp slippage per side, the 20% policy lost 86.65 USDC in June–July and 258.14 USDC in August–December 1. The 30% policy issued fewer alerts and lost 2.68 and 15.55 USDC. Every fully priced pair at 30% triggered both stops. Some alerts have unresolved executions, so an exact return across every alert is unknown. [Full scorecard](evidence/scorecard.csv)

## Returns on verified trades

The two simulated books started each test period with 1,250 USDC apiece. Each entered 100 USDC per alert. The table gives net USDC and return on the combined 2,500 USDC. Cash earned zero. The two cutoffs overlap. Unknown pairs have no assigned P&L. Slippage changes the entry price and barrier levels, so some executions become identifiable at one setting only. No fully priced pair was blocked for capital.

| Slippage per side | Period | Cutoff | Issued | Both legs priced | Verified no entry | Unknown | Net USDC | Account return |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 2.5 bp | June–July | ≥20% | 490 | 303 | 1 | 186 | −86.65 | −3.47% |
| 2.5 bp | August–Dec 1 | ≥20% | 1,551 | 933 | 2 | 616 | −258.14 | −10.33% |
| 2.5 bp | June–July | ≥30% | 14 | 9 | 0 | 5 | −2.68 | −0.11% |
| 2.5 bp | August–Dec 1 | ≥30% | 77 | 53 | 0 | 24 | −15.55 | −0.62% |
| 5 bp | June–July | ≥20% | 490 | 324 | 1 | 165 | −127.13 | −5.09% |
| 5 bp | August–Dec 1 | ≥20% | 1,551 | 1,001 | 2 | 548 | −377.97 | −15.12% |
| 5 bp | June–July | ≥30% | 14 | 9 | 0 | 5 | −3.57 | −0.14% |
| 5 bp | August–Dec 1 | ≥30% | 77 | 55 | 0 | 22 | −21.60 | −0.86% |

At the 20% cutoff and base slippage, the 1,236 fully priced pairs generated **+1.30 USDC gross**, incurred **346.08 USDC** in fees and slippage, and paid less than one cent in net funding. Only 36 pairs made money after costs. At 30%, both stops fired on all 9 fully priced pairs early and all 53 late. In the later period at that cutoff, the median five-minute volatility was 0.0065% and the median take-profit distance was 0.0259%. On 55 of 77 issued alerts, an unchanged next print could already trigger both stops because they were set from entry prices adjusted for adverse slippage. [Brackets at issuance](evidence/thresholds-and-costs.csv)

## What the archive establishes

At each alert we froze that coin's preceding five-minute realized volatility. Each side placed its own take-profit at 4× and its stop at 1× this distance. We assumed a five-minute timeout from entry. Exits used the next eligible verified trade at least two seconds after trigger. We charged 4.5 bp taker fees on actual filled entry and exit notionals, adverse slippage on both fills and historical funding while held. These executions are historical trade-price proxies. Alerts with unknown movement labels remained eligible. [Protocol](PROTOCOL.md)

The primary scenario requires an identifiable price at the first qualifying millisecond. Different prices at that millisecond were a frequent source of unknowns. Taking the first print in archive order as a sensitivity priced 435 and 1,343 pairs at ≥20%, for net losses of 121.70 and 372.50 USDC at base costs. At ≥30% the same sensitivity priced 12 and 67 pairs, for losses of 3.06 and 20.57 USDC. The result remains negative in every period and cost scenario examined. [Execution status](evidence/leg-status.csv) · [Archive coverage](evidence/archive-days.csv)

## Reproduce the replay

From the recovery checkout, run `bash reports/dsp-three-percent/full-history/scaled/paired-trades/run.sh`. Restore the [original warning ledger and widths](../README.md) and the [native execution archive](../../two-sided/README.md). Runtime files `legs.parquet`, `pairs.parquet` and the verified minute extracts are under `.runtime/dsp-v3/five-times-period-vol/paired-trades/`. The verification independently reconciled 12,899 individual priced leg records across scenarios and all 16 scorecard rows. [Artifact hashes](evidence/sources.json) · [Verification](evidence/verification.json)
