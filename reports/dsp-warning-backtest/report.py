"""Write the reviewed plain-language summary and its evidence tables."""
import json
import shutil
import pandas as pd
from inputs import HERE, OUT, sha


def usd(x):
    return f"${x:,.2f}" if x>=0 else f"-${-x:,.2f}"


def main():
    dst=HERE/"evidence"
    dst.mkdir(exist_ok=True)
    names=["input-hashes.json","summary-tick.csv","summary-candle.csv","slippage-tick.csv",
           "slippage-candle.csv","optimistic-entry.csv","verification.txt"]
    for file in names:
        shutil.copyfile(OUT/file,dst/file)
    data={n:pd.read_csv(OUT/f"summary-{n}.csv").set_index(["panel","stage","policy"]) for n in ("tick","candle")}
    opt=pd.read_csv(OUT/"optimistic-entry.csv").set_index(["panel","stage","policy"])
    primary=data["tick"].loc["outer","all"]
    later=data["tick"].loc["transfer","all"]
    delayed=data["candle"].loc["outer","all"]
    favorable=opt.loc["outer","all"]
    policies=("all","stronger_half")
    labels=("All alerts","Stronger half")
    window_names={"confirmation":"June–July","reserve":"August–December 1"}

    def full_row(name,row):
        return (f"| {name} | {int(row.valued):,} / {int(row.alerts):,} | {usd(row.gross+row.funding)} | "
                f"{usd(row.fees)} | {usd(row.slippage)} | **{usd(row.net)}** | {usd(row.avg_net)} |")

    def dollars(l):
        return ", ".join(usd(l.loc[k].net) for k in policies)

    def stress_rows(s):
        return [f"| {window_names[period]} | " + " | ".join(
                    f"{usd(s.loc['outer',period,p].net)} ({int(s.loc['outer',period,p].valued):,})" for p in policies)
                + " |" for period in window_names]

    reception={}
    for folder in ("trade-days","portal"):
        paths=(OUT/"raw"/folder).glob("*.json")
        receipts=[json.loads(path.read_text()) for path in paths]
        reception[folder]=(sum(r.get("status")=="fetched" for r in receipts),len(receipts))

    results=[
        "# Backtest of Centrypto movement alerts",
        "",
        f"Neither policy made money at the tested fees and slippage. Entering near the alert and exiting at the five-minute deadline gave **{usd(primary.loc['all'].net)}** when taking every priced alert and **{usd(primary.loc['stronger_half'].net)}** for the stronger half. Each position used 1,000 USDC. The stronger half took fewer trades, so net per trade is the comparable measure.",
        "",
        "| Near-immediate entry | Priced / issued | Before fees and slippage, with funding | Taker fees | Slippage | Net USDC | Net per priced trade |",
        "|---|---:|---:|---:|---:|---:|---:|",
        *[full_row(n,primary.loc[p]) for n,p in zip(labels,policies)],
        "",
        f"With zero slippage and the same fees, totals were **{usd(primary.loc['all'].fee_only_net)}** and **{usd(primary.loc['stronger_half'].fee_only_net)}**. The all-alert total includes the stronger half. The alerts outside the stronger half added {usd(primary.loc['other_alerts'].net)} on {int(primary.loc['other_alerts'].valued):,} priced trades. Seven-day resampling intervals for average net per priced trade are {usd(primary.loc['all'].avg_net_ci_lo)} to {usd(primary.loc['all'].avg_net_ci_hi)} for all alerts and {usd(primary.loc['stronger_half'].avg_net_ci_lo)} to {usd(primary.loc['stronger_half'].avg_net_ci_hi)} for the stronger half.",
        "",
        "| Original period | All alerts net USDC (priced trades) | Stronger half net USDC (priced trades) |",
        "|---|---:|---:|",
        *stress_rows(data["tick"]),
        "",
        f"The separate schedule on the same historical dates also lost money at near-immediate entry. The all-alert and stronger-half totals were {dollars(later)}, covering {int(later.loc['all'].valued)} of {int(later.loc['all'].alerts)} and {int(later.loc['stronger_half'].valued)} of {int(later.loc['stronger_half'].alerts)} alerts, respectively.",
        "",
        "## What the alerts tell us",
        "",
        "**The alert predicts a direction for the first move.** It uses recent one-minute returns and ranges as clues, then estimates which eligible coin will cross its upper or lower threshold first with at least 60 seconds of lead. Its confidence score is the estimated chance of that particular coin-and-direction call. The forecast target ends at the first crossing. Move size, speed, and follow-through after the crossing are separate questions. [Model target](../dsp-movement-joint/PROTOCOL.md)",
        "",
        f"**Confidence helps prioritize warnings.** The stronger half retained 341 of 484 verified correct warnings while issuing 2,484 of 5,098 alerts. In the trade replay its average result improved by {usd(primary.loc['stronger_half'].avg_net-primary.loc['all'].avg_net)} per priced trade versus all alerts. On its own, the confidence score did too little to cover the roughly 0.14% modeled round-trip cost. [Warning study and outcome bounds](../dsp-warning-issuance/README.md)",
        "",
        "**Trade value depends on how much price moves in the predicted direction after entry.** Centrypto's separate five-minute size forecast estimates absolute close-to-close return. The replay here uses only the signed alert and its confidence score. Whether a forecast of the remaining signed return can select trades that clear costs is an open question. The economic conclusion applies to the tested entries and five-minute deadline. [Size forecast definition](../dsp-program-continuation/TARGET_REGISTER.csv)",
        "",
        "## Entry timing and data coverage",
        "",
        f"Waiting until the next minute priced {int(delayed.loc['all'].valued):,} of {int(delayed.loc['all'].alerts):,} calls and {int(delayed.loc['stronger_half'].valued):,} of {int(delayed.loc['stronger_half'].alerts):,} stronger calls. The totals were **{dollars(delayed)}**. The later entry uses the native minute opening print as a price proxy, with the candle timestamp as the execution clock.",
        "",
        f"A supplementary favorable-price check gave every priced signal the low of the alert minute when buying or its high when selling, while keeping the five-minute exit and the same trading costs. It also credited possible funding receipts and ignored funding charges. Even that assumption returned **{dollars(favorable)}** on {int(favorable.loc['all'].valued):,} and {int(favorable.loc['stronger_half'].valued):,} alerts. These results cover alerts whose entry candle and exit open were available.",
        "",
        f"Unpriced near-immediate trades remain in the ledgers. Available trade windows from Reservoir numbered {reception['trade-days'][0]} of {reception['trade-days'][1]} days. The partial SQD recovery returned {reception['portal'][0]} successful windows in {reception['portal'][1]} stored attempts out of 286 requested windows. The remaining requests did not need to finish for the native-minute comparison. The replay also used the late-November native recorder, the December 1 Tardis tape and previously cached native windows. Each accepted timestamp had to reconcile with the native minute or the independently checked five-minute price and trade count. The replay kept all unpriced alerts in the ledger. The unresolved all-alert trades would need to average {usd(primary.loc['all'].avg_unknown_needed_to_break_even)} net to offset the priced loss. Unresolved stronger alerts would need {usd(primary.loc['stronger_half'].avg_unknown_needed_to_break_even)} each. These are arithmetic break-even values, with no assertion about the unobserved trades.",
        "",
        "## Trading assumptions and replay",
        "",
        "The original saved network call chooses a long or short in one of 14 native Hyperliquid perpetual markets. The stronger half uses the April confidence cutoff from the earlier forecasting study. The near-immediate proxy starts at the first verified native print from two seconds after the minute begins and exits at the first verified print in the minute that starts at the five-minute deadline. Positions are fixed at 1,000 USDC at entry and use separate capital when they overlap. The replay includes incorrect alerts and trades with no verified movement. It uses no profit targets or stops.",
        "",
        "The cost model charges Hyperliquid’s published base taker fee of 4.5 basis points on each fill and moves both prices against the trade by 2.5 basis points per side. The slippage value is an assumption. Published trades supply execution-price proxies, and realized funding uses the latest native minute close as a price proxy. The code prices additional slippage levels and checks both trade directions, fee arithmetic, funding, timestamp boundaries and the relationship between the two alert groups. [Venue fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) · [Funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)",
        "",
        "Run `bash reports/dsp-warning-backtest/run.sh` from the repository root with the archived inputs and print caches. The inputs come from the [alert issuance study](../dsp-warning-issuance/RECOVERY.md), the [corrected benchmark](../dsp-joint-clock/RECOVERY.md), and the native minute and settled funding archives. Add `--fetch` to populate the historical print cache. Archive availability can change a fresh run.",
        "",
        "[Near-immediate results](evidence/summary-tick.csv) · [Next-minute results](evidence/summary-candle.csv) · [Slippage sensitivity](evidence/slippage-tick.csv) · [Favorable entry check](evidence/optimistic-entry.csv) · [Trade ledger digests](evidence/ledger-hashes.json) · [Verification](evidence/verification.txt) · [Locked policy](PROTOCOL.md)",
        "",
    ]
    ledgers={}
    for name in ("tick","candle"):
        file=OUT/f"trades-{name}.parquet"
        ledgers[str(file.relative_to(HERE.parents[1]))]=sha(file)
    (dst/"ledger-hashes.json").write_text(json.dumps(ledgers,indent=2)+"\n")
    (HERE/"README.md").write_text("\n".join(results))


if __name__=="__main__":
    main()
