"""Publish tables, report and compact per-clock evidence."""
import json
import shutil
import numpy as np
import pandas as pd

from inputs import HERE, OUT
from lead import BANDS

EVIDENCE = HERE/"evidence"
MAIN=("network","incumbent","joint_tree")
NAMES={"network":"Network joint score","incumbent":"Incumbent with side head","joint_tree":"Joint tree",
       "network_action":"Network action score"}
PERIODS=("confirmation","reserve","all")
PERIOD_NAME=dict(confirmation="June–July",reserve="August–December 1",all="All")


def operating(panel):
    return pd.read_csv(OUT/f"{panel}-scorecard.csv").set_index(["scope","arm","policy","target"])


def interval(r,n):
    return f"{int(r[f'{n}_lower']):,}–{int(r[f'{n}_upper']):,}"


def export():
    for name in ("thresholds.csv","calibration.json","checkpoint-verification.json","archive-hashes.json",
                 "transfer-seal.json","transfer-coverage.csv","verification.txt"):
        shutil.copyfile(OUT/name,EVIDENCE/name)
    roster=pd.read_csv(HERE.parent/"dsp-movement-joint/evidence/roster.csv").set_index("asset").permanent_id.str.split(":").str[-1]
    for panel in ("outer","transfer"):
        for name in ("scorecard","paired","per-contract","directions","reliability","brier",
                     "incumbent-either-direction","clock-coverage"):
            file=f"{panel}-{name}.csv"
            if name=="per-contract":
                data=pd.read_csv(OUT/file)
                data.insert(4,"symbol",data.asset.map(roster))
                data.to_csv(EVIDENCE/file,index=False)
            else:
                shutil.copyfile(OUT/file,EVIDENCE/file)
        f=pd.read_parquet(OUT/f"{panel}-clock-ledger.parquet")
        f=f[f.arm.isin(MAIN)].copy()
        decisions=pd.read_parquet(OUT/f"{panel}-issuance.parquet")
        for q in (25,50,75):
            for policy in ("score","hash","matched_hash"):
                k=decisions[(decisions.policy==policy)&(decisions.target==q)]
                f=f.merge(k[["origin","arm","issued"]].rename(columns={"issued":f"{policy}_{q}"}),
                          on=["origin","arm"],validate="one_to_one")
        f["symbol"]=f.asset.map(roster)
        f["direction"]=np.where(f.pred_side.eq(1),"up","down")
        f["decision_utc"]=pd.to_datetime(f.origin+1000,unit="ms",utc=True)
        f.to_csv(EVIDENCE/f"{panel}-warnings.csv.gz",index=False,
                 compression={"method":"gzip","compresslevel":6,"mtime":0})


def print_row(panel,phase,arm,policy,q):
    r=panel.loc[phase,arm,policy,q]
    return (f"| {NAMES[arm]} | {int(r.scheduled):,} | {int(r.issued):,} ({r.issued_pct:.1f}%) | "
            f"{interval(r,60)} | {interval(r,90)} | {interval(r,120)} | {interval(r,180)} | "
            f"{r['60_precision_lower']:.1f}% | {int(r['60_suppressed']):,} |")


def report():
    original=operating("outer")
    transfer=operating("transfer")
    pair=pd.read_csv(OUT/"outer-paired.csv")
    tp=pd.read_csv(OUT/"transfer-paired.csv")
    o=original.loc["all","network","score",50]
    forced=original.loc["all","network","forced",100]
    hashed=original.loc["all","network","matched_hash",50]
    t=transfer.loc["all","network","score",50]
    pat=transfer.loc["all","joint_tree","score",50]
    coverage=pd.read_csv(OUT/"transfer-clock-coverage.csv").set_index("scope").loc["all"]
    windows=pd.read_csv(OUT/"transfer-coverage.csv")
    leading=pair.query("a=='network' and b=='joint_tree' and target==50")
    early,late=[leading[(leading.scope==s)&(leading.lead==120)].iloc[0] for s in PERIODS[:2]]
    tr_early,tr_late=[tp.query("a=='network' and b=='joint_tree' and target==50 and lead==120 and scope==@s").iloc[0]
                      for s in PERIODS[:2]]
    w=pd.read_parquet(OUT/"transfer-recovery.parquet")
    wi=int(w.accepted.sum())
    exact=int((w.accepted&w.exact_ms.ge(0)).sum())
    portal = [json.loads(p.read_text()) for p in (OUT/"transfer-source/portal").glob("*.json")]
    recorder = json.loads((OUT/"transfer-source/recorder/receipts.json").read_text())
    l=[
    "# Which signed warnings are worth issuing?",
    "",
    f"At April's half-volume cutoff, the network issued **{int(o.issued):,} of {int(o.scheduled):,} warnings** and retained **{int(o['60_lower'])} of {int(forced['60_lower'])}** verified correct calls. That is **{o['60_lower']/forced['60_lower']:.1%}** of the benchmark's hits on **{o.issued_pct:.1f}%** of its workload. An outcome-blind hash kept **{int(hashed['60_lower'])}** hits with exactly the same number of alerts in each period. At least **{int(o['120_lower'])}** selected warnings had two full minutes of lead and **{int(o['180_lower'])}** had three.",
    "",
    f"The joint tree issued {int(original.loc['all','joint_tree','score',50].issued):,} warnings at its April half-volume cutoff and got {int(original.loc['all','joint_tree','score',50]['60_lower'])} joint calls right. The network led in both original periods at two minutes. Its verified count led by +{int(early.gain)} early and +{int(late.gain)} later. The corresponding bounds from the available outcomes were {int(early.bound_lo):+d} to {int(early.bound_hi):+d} and {int(late.bound_lo):+d} to {int(late.bound_hi):+d} calls.",
    "",
    "## Original schedule and lead time",
    "",
    "A correct call has the first eligible coin, the right side, and enough lead. The same first coin must win at every lead requirement. Every interval in the table runs from guaranteed correct calls to calls that could be correct with the remaining native time and outcome uncertainty. A one-minute candle around a cutoff can leave lead uncertain even when it establishes the winner and direction. Bounds for individual intervals can overlap.",
    "",
    "| Policy | Scheduled | Issued | ≥60 s | ≥90 s | ≥120 s | ≥180 s | Verified correct / issued at ≥60 s | Verified correct suppressed at ≥60 s |",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    *[print_row(original,"all","network","score",q) for q in (25,50,75)],
    print_row(original,"all","network","forced",100),
    *[print_row(original,"all",arm,"score",50) for arm in ("incumbent","joint_tree","network_action")],
    "",
    "![Correct warnings retained as issuance falls](evidence/retained-warnings.png)",
    "",
    "The forced replay reproduced 484 network, 424 incumbent and 450 joint-tree hits on exactly 5,098 original decision clocks. The 3,037-clock recovery extract contributed 64 correct network calls at 60–<90 s, 29 at 90–<120 s and 74 at ≥120 s. Across all scheduled clocks the corresponding counts are " +
    ", ".join(f"{interval(forced,b)} at {title}" for b,title in zip(BANDS,("60–<90 s","90–<120 s","≥120 s"))) +
    ". Some otherwise verified hits have lead intervals that cross a band boundary. The original slot-level benchmark is preserved in the scorecard.",
    "",
    f"The same-workload hash kept {int(hashed['120_lower'])} verified two-minute warnings and {int(hashed['180_lower'])} three-minute warnings. In June–July the score gate guaranteed 35 two-minute warnings and the hash kept 39. In the later period the counts were 66 and 42. A gain in two-minute warnings over withholding by hash was thus pooled and concentrated in the later period.",
    "",
    "| Period | Network issued | Joint tree issued | Verified ≥60 s, network / tree | Verified ≥120 s, network / tree | Verified ≥180 s, network / tree |",
    "|---|---:|---:|---:|---:|---:|",
    *[f"| {PERIOD_NAME[s]} | {int(original.loc[s,'network','score',50].issued):,} | {int(original.loc[s,'joint_tree','score',50].issued):,} | " +
      " | ".join(f"{int(original.loc[s,'network','score',50][f'{lead}_lower'])} / {int(original.loc[s,'joint_tree','score',50][f'{lead}_lower'])}" for lead in (60,120,180)) + " |" for s in PERIODS[:2]],
    "",
    "## What drives the gain",
    "",
    "The confidence gate uses the highest probability of a particular coin and side. The action-only gate uses the total probability that any coin will have an actionable move. At the half-volume setting that rule gave 151 correct signed calls on 2,385 alerts. Its selected decisions included 1,085 verified too-soon races. The average network joint score was 10.74% on all original clocks, with a recovered hit rate of 9.49% and an upper bound of 9.69%. Fit-period tree calibrations underestimated later correctness, averaging 3.51% for the incumbent and 3.41% for the joint tree. The reliability tables include empty and too-soon clocks and bound the unknown outcomes.",
    "",
    "At the half-volume setting, swapping the network direction head for the tree head on the same network-selected coins reduced 341 verified calls to 329. Swapping the tree head for the network head on the same joint-tree coins raised its 273 to 280. Selecting the network coin on first-coin probability alone gave 342 calls on the network's fixed issuance mask. Its original joint pick gave 341. The joint tree moved from 273 to 269. The number of correct two-minute warnings and the paired comparisons for each of these changes are in the scorecards. Selection counts and hits for all 14 contracts are linked below.",
    "",
    "The incumbent's either-direction measure remains a separate target. It can credit a later coin that moves within the window, while a signed first-coin warning requires the first eligible move. The separate ledger counts its distinct catches under each threshold.",
    "",
    "## Transfer to disjoint clocks on familiar dates",
    "",
    f"The plan locked {int(t.scheduled):,} separate clocks on the same 184 dates before replaying their outcomes. Their evaluation windows and incoming rearm reference buckets cannot overlap the first panel's evaluation windows. There were {int(windows.contract_windows.sum()):,} linked native contract windows across all eligible competitors. Trade retrieval supplied {wi:,} admissible amendments, including {exact:,} exact first crossings. Native race evidence established {int(coverage.known_winner):,} actionable winners ({int(coverage.known_winner_and_side):,} with a known direction), {int(coverage.verified_empty)} empty decisions and {int(coverage.proved_too_soon)} decisions with a proved too-soon move. The race or its actionable lead remained uncertain on {int(coverage.unresolved)} clocks.",
    "",
    f"The late public block archive returned complete responses for {sum(r['status']=='fetched' for r in portal)} of {len(portal)} requests. The historical recorder provided {sum(r['rows'] for r in recorder['days']):,} native trades for validation. The retained ledger includes unsupported windows and distinguishes them from native windows with verified outcomes.",
    "",
    "| Policy at April half-volume threshold | Scheduled | Issued | ≥60 s | ≥90 s | ≥120 s | ≥180 s | Verified correct / issued at ≥60 s | Verified correct suppressed at ≥60 s |",
    "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    *[print_row(transfer,"all",arm,"score",50) for arm in MAIN],
    "",
    f"The transfer panel gave the network {int(t['60_lower'])} verified signed hits versus {int(pat['60_lower'])} for the joint tree. At two minutes the network's verified gain was {int(tr_early.gain):+d} early and {int(tr_late.gain):+d} later. The corresponding identification bounds were {int(tr_early.bound_lo):+d} to {int(tr_early.bound_hi):+d} and {int(tr_late.bound_lo):+d} to {int(tr_late.bound_hi):+d} calls. These dates have been used in prior research. The transfer measures sensitivity to clock selection on familiar dates.",
    "",
    f"The paired seven-day interval for the network's two-minute gain on the transfer clocks was {tr_early.scheduled_boot_lo:+.2f} to {tr_early.scheduled_boot_hi:+.2f} per 100 scheduled decisions in June–July and {tr_late.scheduled_boot_lo:+.2f} to {tr_late.scheduled_boot_hi:+.2f} later. Those sampling intervals measure date-to-date variation separately from the identification bounds.",
    "",
    "At the tested workload, a follow-up can isolate the two proposed mechanisms. One matched comparison should disturb the ordering of the 16-minute path while preserving recent returns and aggregate activity. A separate comparison should remove peer information while holding the same contract's price history, opportunity set, availability and fitting schedule fixed. The score gain measures warning quality. Economic value would require its own evaluation.",
    "",
    "## Reproducibility",
    "",
    "The 146,180-parameter network and both saved task-matched heads reproduced the archived candidate predictions. The archived incumbent predictions and pre-April fitting data reconstructed its original outputs bit-for-bit on all 64,273 candidate rows. The no-action probability recovered from eligible coin probabilities matched direct checkpoint inference within 0.00000022. The April schedule had 833 eligible decisions. SHA-256 receipts cover the checkpoints, native inputs, selected keys and thresholds.",
    "",
    "- [Sealed protocol](PROTOCOL.md) · [Runnable replay and archive](RECOVERY.md)",
    "- [Original scorecard](evidence/outer-scorecard.csv) · [Transfer scorecard](evidence/transfer-scorecard.csv) · [April thresholds](evidence/thresholds.csv)",
    "- [Original paired intervals and bounds](evidence/outer-paired.csv) · [Transfer paired intervals and bounds](evidence/transfer-paired.csv)",
    "- [Original per-clock warnings](evidence/outer-warnings.csv.gz) · [Transfer per-clock warnings](evidence/transfer-warnings.csv.gz) · [Transfer window coverage](evidence/transfer-coverage.csv)",
    "- [Original per-contract results](evidence/outer-per-contract.csv) · [Transfer per-contract results](evidence/transfer-per-contract.csv) · [Incumbent either-direction results](evidence/outer-incumbent-either-direction.csv)",
    "- [Original calibration and April bins](evidence/outer-reliability.csv) · [Transfer calibration bins](evidence/transfer-reliability.csv)",
    "",
    ]
    (HERE/"README.md").write_text("\n".join(l))


if __name__=="__main__":
    export()
    report()
