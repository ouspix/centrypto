"""Publish the compact, auditable scorecard and recovery summary."""
import json
import shutil
import pandas as pd
from plan import HERE, OUT
from joint_replay import adjudicated


def span(row):
    return f"{row.sampling_lo_pct_points:+.2f} to {row.sampling_hi_pct_points:+.2f}"


def main():
    dest=HERE/"evidence"
    dest.mkdir(exist_ok=True)
    for name in ("scorecard.csv","paired.csv","resolution.csv","timestamp-coverage.csv","recovery.csv",
                 "target-alerts.csv","verify.log"):
        shutil.copyfile(OUT/name,dest/name)
    a=adjudicated()
    positive=a.accepted & a.exact_ms.ge(0)
    clears=a.accepted & a.exact_ms.eq(-1)
    a.to_parquet(OUT/"final-window-ledger.parquet",index=False,compression="zstd")
    truth=pd.read_parquet(OUT/"timestamps.parquet").query("targeted")
    s=pd.read_csv(OUT/"scorecard.csv").set_index(["version","scope","arm"])
    p=pd.read_csv(OUT/"paired.csv").set_index(["version","scope","comparator"])
    resolution=pd.read_csv(OUT/"resolution.csv").set_index("scope")
    all_=resolution.loc["all"]
    tree="frozen_side_tree"
    primary=["confirmation","reserve","all"]
    labels=["June–July","August–December 1 cutoff","Total"]
    table=[]
    for scope,title in zip(primary,labels):
        oldtree=s.loc["original",scope,tree]; oldnet=s.loc["original",scope,"network"]
        newtree=s.loc["recovered",scope,tree]; newnet=s.loc["recovered",scope,"network"]
        pair=p.loc["recovered",scope,tree]
        table.append(f"| {title} | {int(newtree.alerts):,} | {int(oldtree.joint_hits)} / {int(oldnet.joint_hits)} | "
                     f"{int(newtree.joint_hits)} / {int(newnet.joint_hits)} | {int(pair.joint_delta):+d} | "
                     f"{int(pair.lower):+d} to {int(pair.upper):+d} | {span(pair)} |")
    nt=s.loc["recovered","all","network"]; tr=s.loc["recovered","all",tree]
    jt=[int(s.loc["recovered",k,"joint_tree"].joint_hits) for k in primary]
    net=[int(s.loc["recovered",k,"network"].joint_hits) for k in primary]
    proved=truth.first_ms.notna()
    ties=(truth.clock_proof=="exact_time_shared_by_coins") & truth.winner.lt(0)
    check_hours=pd.read_parquet(OUT/"hours/validated.parquet")
    sqd=[json.loads(i.read_text()) for i in (OUT/"portal").glob("*.json")]
    recorder=json.loads((OUT/"recorder/receipts.json").read_text())
    lines=["# Exact native trade times change the later-period winner","",
        f"The deep network made more verified joint calls in **both periods**. It called the first eligible coin, its direction and at least 60 seconds of lead correctly **{int(nt.joint_hits)} times**, against **{int(tr.joint_hits)}** for the incumbent coin tree with its frozen direction head. All models issued one alert at each of the same 5,098 scheduled clocks. The original comparison favored the network in June–July and the incumbent by five in the later period. [Original study](../dsp-movement-joint/README.md)","",
        "| UTC period | Alert slots | Original tree / network | Recovered tree / network | Network gain | Remaining-outcome bounds, calls | Paired 95% block interval, extra calls per 100 alerts |",
        "|---|---:|---:|---:|---:|---:|---:|",*table,"",
        f"The separate tree trained directly on the joint target scored {jt[0]} early and {jt[1]} later ({jt[2]} total). The network scored {net[0]} and {net[1]}. On the primary comparison the remaining-outcome bounds preserve the network's observed lead in each period. These are counts on previously examined dates. The block intervals measure sampling variation in verified paired results using 4,000 synchronized seven-day calendar resamples. The bounds separately allow any remaining feasible race outcomes and cancel identical predictions. Neither establishes future performance or the profitability of acting on an alert. [All fixed arms](evidence/scorecard.csv) · [Paired uncertainty](evidence/paired.csv)","",
        "## What happened on the 3,037 uncertain clocks","",
        f"The recovery identified whether an actionable first coin existed on **{int(all_.resolved):,}** clocks. On {int(all_.known_winner):,}, the first coin and side were known and the move left at least a minute to act. On {int(all_.too_soon):,}, a move happened too soon. On {int(all_['empty'])}, there was no new episode within the eligible window. **{int(all_.remaining)}** still had an unresolved first coin or lead. Of those, {int(ties.sum())} had two or more proved first coins at the same native millisecond. The number of previously identified clocks whose winner or side changed was {int(all_.previously_known_changed)} out of 2,061. [Resolution by period](evidence/resolution.csv)","",
        f"The archive establishes an exact earliest crossing millisecond on **{int(proved.sum()):,}** targeted clocks, including some simultaneous crossings. Certifying that a warning was too late can require less evidence than identifying the first trade to the millisecond. A no-episode window has no crossing timestamp. The downloadable ledger has all 3,037 original clocks with UTC decision time, earliest proved timestamp where available, lead, first-print witnesses, model calls and each model's verdict. [Per-alert UTC ledger](evidence/target-alerts.csv) · [Timestamp coverage](evidence/timestamp-coverage.csv)","",
        "## Where the trades came from","",
        f"The requests covered {len(a):,} distinct contract and reference windows. The recovery admitted **{int(positive.sum()):,}** exact first crossings and **{int(clears.sum()):,}** verified clear windows. It left {int((~a.accepted).sum()):,} windows without an admissible amendment. A single race can depend on several rivals and on the preceding rearm window, so these numbers count different things from alerts. [Window recovery methods](evidence/recovery.csv)","",
        f"Hydromancer provided native taker fills for all 170 dates from June 1 to November 17. Ironflow supplied an overlapping trade tape. After November 17, complete SQD block queries succeeded for {sum(r['status']=='fetched' for r in sqd)} of {len(sqd)} initial requests. The historical recorder supplied {sum(q['rows'] for q in recorder['days']):,} native trade rows from {len(recorder['days'])} dates, and the December 1 Tardis sample supplied another cross-check. Focused block requests addressed remaining competitors. Incomplete responses, disagreements and unresolved ties stay visible in the ledgers. [Hydromancer Reservoir](https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir) · [Ironflow native trades](https://huggingface.co/datasets/ironflow/hyperliquid-trades) · [SQD fills](https://sqd.dev/learn/hyperliquid-perps-data/) · [Tardis](https://docs.tardis.dev/historical-data-details/hyperliquid)","",
        f"Sparse minutes needed an independent completeness check. For {int(check_hours.state.eq('verified').sum()):,} of {len(check_hours):,} queried contract-hours, the whole native trade tape matched Hyperliquid's hourly OHLC, volume and trade count. A matched full hour could validate a five-minute slice when it agreed trade for trade with that slice and with observed native evidence. Each reported timestamp comes from a trade. A confirmed singleton first-hit minute could also be checked independently of missing or conflicting prints elsewhere in the bucket. [Hourly validation refinement](HOURLY_VALIDATION.md) · [Venue candle API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)","",
        "The 14-contract roster, frozen barrier and rearm rules, eligible coins, model probabilities, selected coins, predicted directions, decision time at origin +1 second, and exclusive origin +5-minute end were retained. No models were fitted and no live alerts or orders were issued. The market cutoff remains December 1, 2026 at 07:40 UTC. [Protocol](PROTOCOL.md) · [Replay and archive](RECOVERY.md) · [Verification](evidence/verify.log)",""]
    (HERE/"README.md").write_text("\n".join(lines))


if __name__=="__main__":
    main()
