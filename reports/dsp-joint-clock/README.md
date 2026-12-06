# Exact native trade times change the later-period winner

The deep network made more verified joint calls in **both periods**. It called the first eligible coin, its direction and at least 60 seconds of lead correctly **484 times**, against **424** for the incumbent coin tree with its frozen direction head. All models issued one alert at each of the same 5,098 scheduled clocks. The original comparison favored the network in June–July and the incumbent by five in the later period. [Original study](../dsp-movement-joint/README.md)

| UTC period | Alert slots | Original tree / network | Recovered tree / network | Network gain | Remaining-outcome bounds, calls | Paired 95% block interval, extra calls per 100 alerts |
|---|---:|---:|---:|---:|---:|---:|
| June–July | 1,703 | 103 / 115 | 146 / 171 | +25 | +23 to +29 | +0.29 to +2.58 |
| August–December 1 cutoff | 3,395 | 207 / 202 | 278 / 313 | +35 | +25 to +44 | +0.12 to +1.92 |
| Total | 5,098 | 310 / 317 | 424 / 484 | +60 | +48 to +73 | +0.43 to +1.92 |

The separate tree trained directly on the joint target scored 164 early and 286 later (450 total). The network scored 171 and 313. On the primary comparison the remaining-outcome bounds preserve the network's observed lead in each period. These are counts on previously examined dates. The block intervals measure sampling variation in verified paired results using 4,000 synchronized seven-day calendar resamples. The bounds separately allow any remaining feasible race outcomes and cancel identical predictions. Neither establishes future performance or the profitability of acting on an alert. [All fixed arms](evidence/scorecard.csv) · [Paired uncertainty](evidence/paired.csv)

## What happened on the 3,037 uncertain clocks

The recovery identified whether an actionable first coin existed on **2,967** clocks. On 1,149, the first coin and side were known and the move left at least a minute to act. On 1,700, a move happened too soon. On 118, there was no new episode within the eligible window. **70** still had an unresolved first coin or lead. Of those, 13 had two or more proved first coins at the same native millisecond. The number of previously identified clocks whose winner or side changed was 0 out of 2,061. [Resolution by period](evidence/resolution.csv)

The archive establishes an exact earliest crossing millisecond on **2,850** targeted clocks, including some simultaneous crossings. Certifying that a warning was too late can require less evidence than identifying the first trade to the millisecond. A no-episode window has no crossing timestamp. The downloadable ledger has all 3,037 original clocks with UTC decision time, earliest proved timestamp where available, lead, first-print witnesses, model calls and each model's verdict. [Per-alert UTC ledger](evidence/target-alerts.csv) · [Timestamp coverage](evidence/timestamp-coverage.csv)

## Where the trades came from

The requests covered 15,810 distinct contract and reference windows. The recovery admitted **14,475** exact first crossings and **1,027** verified clear windows. It left 308 windows without an admissible amendment. A single race can depend on several rivals and on the preceding rearm window, so these numbers count different things from alerts. [Window recovery methods](evidence/recovery.csv)

Hydromancer provided native taker fills for all 170 dates from June 1 to November 17. Ironflow supplied an overlapping trade tape. After November 17, complete SQD block queries succeeded for 103 of 310 initial requests. The historical recorder supplied 188,480 native trade rows from 10 dates, and the December 1 Tardis sample supplied another cross-check. Focused block requests addressed remaining competitors. Incomplete responses, disagreements and unresolved ties stay visible in the ledgers. [Hydromancer Reservoir](https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir) · [Ironflow native trades](https://huggingface.co/datasets/ironflow/hyperliquid-trades) · [SQD fills](https://sqd.dev/learn/hyperliquid-perps-data/) · [Tardis](https://docs.tardis.dev/historical-data-details/hyperliquid)

Sparse minutes needed an independent completeness check. For 1,150 of 1,209 queried contract-hours, the whole native trade tape matched Hyperliquid's hourly OHLC, volume and trade count. A matched full hour could validate a five-minute slice when it agreed trade for trade with that slice and with observed native evidence. Each reported timestamp comes from a trade. A confirmed singleton first-hit minute could also be checked independently of missing or conflicting prints elsewhere in the bucket. [Hourly validation refinement](HOURLY_VALIDATION.md) · [Venue candle API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)

The 14-contract roster, frozen barrier and rearm rules, eligible coins, model probabilities, selected coins, predicted directions, decision time at origin +1 second, and exclusive origin +5-minute end were retained. No models were fitted and no live alerts or orders were issued. The market cutoff remains December 1, 2026 at 07:40 UTC. [Protocol](PROTOCOL.md) · [Replay and archive](RECOVERY.md) · [Verification](evidence/verify.log)
