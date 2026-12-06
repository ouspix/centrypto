"""Rescore unchanged pick and side bits. Preserve the published baseline."""
import argparse
import numpy as np
import pandas as pd
from plan import CLOCK, HERE, JOINT, KEY, MIN, OUT, PERIOD, STAGES, frame, starting
from dataset import races, revised_catalog
from score_joint import comparisons, grade, issuance, summarize
from study_common import audit, label_alerts, one


def adjudicated(level="final"):
    w=pd.read_parquet(OUT/"windows.parquet")
    parts=[pd.read_parquet(OUT/f"amendments-{k}.parquet") for k in ("early","late")]
    adds=pd.concat(parts,ignore_index=True)
    assert not adds.duplicated(KEY).any() and len(adds)==len(w)
    pd.testing.assert_index_equal(pd.MultiIndex.from_frame(w[KEY]).sort_values(),
                                  pd.MultiIndex.from_frame(adds[KEY].astype(w[KEY].dtypes)).sort_values(),check_names=True)
    extras={"base":(),"expanded":("supplement.parquet",),"final":("supplement.parquet","block-refinements.parquet","short-refinements.parquet")}
    for extra in extras[level]:
        path=OUT/extra
        if path.is_file():
            g=pd.read_parquet(path)
            if len(g):
                update=pd.MultiIndex.from_frame(g[KEY])
                choose=pd.MultiIndex.from_frame(adds[KEY]).isin(update)
                assert not adds.loc[choose,"accepted"].any() and choose.sum()==len(g) and update.is_unique
                adds=pd.concat([adds[~choose],g],ignore_index=True)
    assert adds[adds.accepted].exact_ms.notna().all()
    return adds


def collect_metrics(graded,tag):
    results=[]
    blocks=[]
    for scope in ("all",*STAGES):
        part=graded if scope=="all" else graded[graded.stage.eq(scope)]
        for arm,g in part.groupby("arm"):
            results.append(dict(version=tag,scope=scope,arm=arm,**summarize(g)))
        blocks.extend(dict(version=tag,scope=scope,**r) for r in comparisons(part))
    return results,blocks


def main(level):
    before=pd.read_parquet(JOINT/"outer-races.parquet")
    uncertain=set(before.loc[before.winner.lt(0),"origin"])
    assert len(uncertain)==3037
    f=frame("outer")
    original=starting()
    c0,p0=races(f,original)
    pd.testing.assert_frame_equal(c0,before)
    pd.testing.assert_frame_equal(p0,pd.read_parquet(JOINT/"outer-possible.parquet"))
    historical=issuance()
    old=grade(historical,c0.rename(columns={"empty":"empty_flag"}),p0)
    saved=pd.read_parquet(JOINT/"alerts.parquet")
    for col in ("origin","asset","stage","arm","pred_up","coin_score","p_up","joint_hit","could_hit"):
        np.testing.assert_array_equal(old[col],saved[col])
    fixes=adjudicated(level)
    new=revised_catalog(original,fixes)
    assert len(new)==len(original) and not new.duplicated(KEY).any()
    c,p=races(f,new)
    panel,*_=one.panel_and_labels()
    opportunities=[]
    for stage,g in f.groupby("stage"):
        opportunities.append(g[KEY+["stage"]].join(audit(g,new[new.stage.eq(stage)],panel,stage)))
    grades=pd.concat(opportunities).sort_index()
    decisions=historical[KEY+["stage","arm","pred_up","p_up","coin_score"]].merge(
        grades,on=KEY+["stage"],sort=False,validate="many_to_one")
    decisions=pd.concat([label_alerts(a) for _,a in decisions.groupby("arm",sort=False)],ignore_index=True)
    after=grade(decisions,c.rename(columns={"empty":"empty_flag"}),p)
    order=["arm","origin"]
    issued=[*KEY,"arm","stage","pred_up","p_up","coin_score"]
    pd.testing.assert_frame_equal(old.sort_values(order)[issued].reset_index(drop=True),
                                  after.sort_values(order)[issued].reset_index(drop=True))
    assert after.groupby("arm").origin.nunique().eq(5098).all() and not after.duplicated(order).any()
    picks=after[["arm","origin","asset","stage","pred_up","p_up","coin_score","right_coin","winner","side",
                "joint_hit","could_hit","status","first_episode"]].merge(
        old[["arm","origin","winner","side","joint_hit","could_hit","status"]],on=["arm","origin"],
        suffixes=("","_old"),validate="one_to_one")
    picks["targeted"]=picks.origin.isin(uncertain)
    picks.to_parquet(OUT/"frozen-alert-replay.parquet",index=False,compression="zstd")
    # Keep one row per alert clock, with actual event milliseconds only for an exact winner.
    events=new[new.episode_start][["episode","cross_lo","cross_hi","exact_cross","first_trade_hit_ms"]]
    clocks=c.merge(before,on="origin",suffixes=("","_old"),validate="one_to_one")
    clocks=clocks.merge(events,on="episode",how="left",validate="many_to_one")
    clocks["targeted"]=clocks.origin.isin(uncertain)
    clocks["period"]=clocks.origin.map(f.drop_duplicates("origin").set_index("origin").stage)
    clocks.to_parquet(OUT/"clock-ledger.parquet",index=False,compression="zstd")
    rows=[]; intervals=[]
    for label,g in (("original",old),("recovered",after),("targeted_only",after[after.origin.isin(uncertain)])):
        r,b=collect_metrics(g,label)
        rows.extend(r); intervals.extend(b)
    scores=pd.DataFrame(rows)
    original_scores=pd.read_csv(HERE.parent/"dsp-movement-joint/evidence/scorecard.csv").query("truth=='outer'")
    z=scores.query("version=='original'").merge(original_scores,left_on=["arm","scope"],right_on=["arm","stage"])
    assert len(z)==15
    for col in ("alerts","joint_hits","coin_hits","no_action","unknown_first_or_lead"):
        np.testing.assert_array_equal(z[col+"_x"],z[col+"_y"])
    scores.to_csv(OUT/"scorecard.csv",index=False)
    pd.DataFrame(intervals).to_csv(OUT/"paired.csv",index=False)
    details=[]
    for scope,g in list(clocks.groupby("period"))+[("all",clocks)]:
        u=g[g.targeted]
        kept=g[~g.targeted]
        details.append(dict(scope=scope,targeted=len(u),resolved=int(u.winner.ge(0).sum()),
            known_winner=int(u.winner.between(0,13).sum()),side_known=int(u.side.ge(0).sum()),
            winner_exact=int((u.winner.between(0,13)&u.exact_cross.eq(True)).sum()),
            too_soon=int(u.short.sum()),empty=int(u["empty"].sum()),remaining=int(u.winner.lt(0).sum()),
            previously_known_changed=int((kept.winner.ne(kept.winner_old)|kept.side.ne(kept.side_old)).sum())))
    pd.DataFrame(details).to_csv(OUT/"resolution.csv",index=False)
    fixes.groupby(["accepted","source","method"],dropna=False).size().rename("windows").to_csv(OUT/"recovery.csv")
    print(pd.DataFrame(details).to_string(index=False),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--level",choices=["base","expanded","final"],default="final")
    main(parser.parse_args().level)
