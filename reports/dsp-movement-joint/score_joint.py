"""Common-clock primary scores, partial identification and attribution."""
import numpy as np
import pandas as pd
from dataset import CLOCK, KEY, OUT, STAGES, frame, groups
from models import choose
from study_common import DAY, label_alerts


def issuance():
    scores = pd.read_parquet(OUT/"tree-scores.parquet")
    net = pd.read_parquet(OUT/"net-scores.parquet")
    scores = scores.merge(net,on=KEY+["stage"],sort=False,validate="one_to_one")
    graded = pd.read_parquet(OUT/"outer-graded.parquet")
    scores = scores.merge(graded,on=KEY+["stage"],sort=False,validate="one_to_one")
    _, _, ix = groups(scores)
    picks = []
    for arm, coin, side, joint in (
        ("frozen_majority","frozen_coin","majority_up",False),
        ("frozen_side_tree","frozen_coin","tree_up",False),
        ("joint_tree","tree_coin","tree_up",True),
        ("network","net_coin","net_up",True),
        ("frozen_side_network","frozen_coin","net_up",False),
    ):
        chosen = choose(scores[coin].to_numpy(),scores[side].to_numpy(),ix,joint)
        g = label_alerts(scores.iloc[chosen].copy())
        g = g.assign(arm=arm, pred_up=g[side].ge(.5), p_up=g[side], coin_score=g[coin])
        picks.append(g)
    alerts = pd.concat(picks,ignore_index=True)
    ref = pd.read_parquet(CLOCK/"replayed-alerts.parquet").query("arm=='price_all_large'")
    chosen = alerts.query("arm=='frozen_side_tree'").sort_values("origin")
    ref = ref.sort_values("origin")
    for col in ["origin","asset","stage","status","episode","certified_lower"]:
        np.testing.assert_array_equal(chosen[col],ref[col])
    return alerts


def grade(g, truth, possible):
    x = g.merge(truth.rename(columns={"episode":"first_episode"}),on="origin",validate="many_to_one")
    x = x.merge(possible,on=KEY,validate="many_to_one")
    x["known_coin"] = x.winner.between(0,13)
    x["right_coin"] = x.known_coin & x.asset.eq(x.winner)
    x["known_picked_side"] = x.right_coin & x.side.ge(0)
    x["joint_hit"] = x.known_picked_side & x.pred_up.eq(x.side)
    x["could_hit"] = np.where(x.pred_up,x.possible_up,x.possible_down)
    assert (x.could_hit | ~x.joint_hit).all()
    return x


def summarize(x):
    side = x[x.known_picked_side]
    return dict(alerts=len(x), known_first=int(x.known_coin.sum()),
        known_first_and_side=int((x.known_coin & x.side.ge(0)).sum()),
        no_action=int(x.winner.eq(14).sum()), empty=int(x.empty_flag.sum()), short=int(x.short.sum()),
        unknown_first_or_lead=int(x.winner.lt(0).sum()),
        coin_hits=int(x.right_coin.sum()), side_denominator=len(side), joint_hits=int(x.joint_hit.sum()),
        joint_pct=100*x.joint_hit.mean(), possible_joint=int(x.could_hit.sum()),
        side_accuracy=side.joint_hit.mean(), side_brier=((side.p_up-side.side)**2).mean(),
        predicted_up=int(x.pred_up.sum()), distinct_joint=x.loc[x.joint_hit,"first_episode"].nunique(),
        any_distinct_catches=int(x.status.eq("catch").sum()), no_crossing_alarms=int(x.status.eq("no_crossing").sum()))


def comparisons(x):
    """Report gain per issued alert using shared seven-day circular UTC blocks."""
    a = x[x.arm.eq("network")].sort_values("origin")
    rows = []
    for ref, b in x[~x.arm.eq("network")].groupby("arm"):
        b = b.sort_values("origin")
        np.testing.assert_array_equal(a.origin,b.origin)
        same = (a.asset.to_numpy()==b.asset.to_numpy()) & (a.pred_up.to_numpy()==b.pred_up.to_numpy())
        ha,hb = a.joint_hit.to_numpy(int),b.joint_hit.to_numpy(int)
        pa,pb = a.could_hit.to_numpy(int),b.could_hit.to_numpy(int)
        lower = np.where(same,0,ha-pb)
        upper = np.where(same,0,pa-hb)
        day = a.origin.to_numpy()//DAY
        grid = np.arange(day.min(),day.max()+1)
        d = pd.DataFrame(dict(day=day,gain=ha-hb,n=1)).groupby("day").sum().reindex(grid,fill_value=0)
        rng = np.random.default_rng(20261206)
        starts = rng.integers(len(d), size=(4000,int(np.ceil(len(d)/7))))
        draw = ((starts[:,:,None]+np.arange(7))%len(d)).reshape(len(starts),-1)[:,:len(d)]
        sims = 100*d.gain.to_numpy()[draw].sum(1)/d.n.to_numpy()[draw].sum(1)
        q = np.quantile(sims,[.025,.975])
        rows.append(dict(comparator=ref,slots=len(a),same_coin_side=int(same.sum()),
            joint_delta=int((ha-hb).sum()), lower=int(lower.sum()), upper=int(upper.sum()),
            pct_point_gain=100*(ha-hb).mean(), sampling_lo_pct_points=q[0],sampling_hi_pct_points=q[1]))
    return rows


def main():
    alerts = issuance()
    all_scores, paired, assets, daily = [], [], [], []
    for view in ("outer","minute","roster"):
        truth = pd.read_parquet(OUT/f"{view}-races.parquet").rename(columns={"empty":"empty_flag"})
        possible = pd.read_parquet(OUT/f"{view}-possible.parquet")
        graded = grade(alerts,truth,possible)
        if view=="outer":
            graded.to_parquet(OUT/"alerts.parquet",index=False,compression="zstd")
            for (stage,arm,asset),g in graded.groupby(["stage","arm","asset"]):
                assets.append(dict(stage=stage,arm=arm,asset=asset,**summarize(g)))
            for (day,stage,arm),g in graded.groupby(["day","stage","arm"]):
                daily.append(dict(day=day,stage=stage,arm=arm,**summarize(g)))
        for stage in (*STAGES,"all"):
            part = graded if stage=="all" else graded[graded.stage.eq(stage)]
            for arm,g in part.groupby("arm"):
                all_scores.append(dict(truth=view,stage=stage,arm=arm,**summarize(g)))
            paired.extend(dict(truth=view,stage=stage,**row) for row in comparisons(part))
    for name,rows in [("scorecard",all_scores),("paired",paired),("per-asset",assets),("daily",daily)]:
        pd.DataFrame(rows).to_csv(OUT/f"{name}.csv",index=False)


if __name__=="__main__":
    main()
