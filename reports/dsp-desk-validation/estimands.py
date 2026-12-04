"""Correct the masked episode bootstrap and label the ridge persistence estimand."""
import numpy as np
import pandas as pd
from desk_common import AUDIT,OUT,DAY,csv,accepted,intervals


def main():
    f=pd.read_parquet(accepted("masked-opportunities.parquet"))
    f=f.loc[f.proxy_gain.notna()]
    total=[]
    for keys,g in f.groupby(["target","ref","scenario"],sort=True):
        facts=g.groupby(["replicate","episode"]).agg(change=("change","mean"),minute=("hidden_minute","first"))
        day=(facts.minute//DAY).rename("day")
        dates=facts.change.groupby(day).agg(["sum","size"]).reindex(np.arange(day.min(),day.max()+1),fill_value=0)
        ep=dict(zip(("target","ref","scenario"),keys),episodes=len(facts),dates=int(dates["size"].gt(0).sum()))
        for v in intervals(dates["sum"],dates["size"]):
            total.append(dict(ep,estimand="episode_weighted",**v))
        filled=np.divide(dates["sum"],dates["size"].clip(lower=1))
        for v in intervals(filled,dates["size"].gt(0)):
            total.append(dict(ep,estimand="equal_day",**v))
    csv("masked-estimands",pd.DataFrame(total))
    m=pd.read_csv(accepted("masked-episodes.csv"))
    assert int(((m.max_length>60)&m.matched).sum())==2
    r=pd.read_csv(accepted("ridge-diagnostic.csv"))
    assert not r.native_gate.any()
    r["estimand"]="frequency agreement across windows with different physical end times"
    r["reference_window_end_delay_bars"]=24
    r["comparison_window_end_delay_bars"]=r.delay
    csv("ridge-interpretation",r)


if __name__=="__main__":
    main()
