"""Separate the published minute-bin estimand from actual lead requirements."""
import numpy as np
import pandas as pd
from desk_common import OUT,csv
from capacity import ARMS,NO_HIT


def main():
    z=pd.read_parquet(OUT/"alert-native-adjudication.parquet")
    records=[]
    for mode in ("capacity","matched"):
        frame=z.loc[z[[f"{arm}_{mode}" for arm in ARMS]].any(axis=1)].copy()
        delta=frame[f"timing_{mode}"].astype(int)-frame[f"incumbent_{mode}"].astype(int)
        for delay in (0,1):
            good=(NO_HIT-1)^((1<<(delay+1))-1)
            known=frame.hit_minute.gt(0)
            original=frame.hit_minute.between(2+delay,5)
            path=frame.first_hit_mask.to_numpy()
            low=np.where(known,original,(path&~good)==0)
            high=np.where(known,original,(path&good)!=0)
            early=(path&((1<<(delay+1))-1))!=0
            boundary=(path&(1<<(delay+1)))!=0
            # Known historical bar, unique first minute at the disputed boundary,
            # and no exact full trade audit to identify the first second.
            temporal=known&boundary&~early&((path&(path-1))==0)&~frame.exact_trade_window
            lo=np.where(delta>0,low,np.where(delta<0,-high.astype(int),0))
            hi=np.where(delta>0,high,np.where(delta<0,-low.astype(int),0))
            records.append(dict(mode=mode,arm="paired",delay=delay,alerts=len(frame),
                original_minute_catches=int((delta*original).sum()),refined_minute_catches=int((delta*low).sum()),
                minute_difference_lower=int(lo.sum()),minute_difference_upper=int(hi.sum()),
                newly_resolved_legacy_unknown=int((~known&(low==high)&delta.ne(0)).sum()),
                first_second_ambiguous=int((temporal&delta.ne(0)).sum())))
            for arm in ARMS:
                use=frame[f"{arm}_{mode}"].to_numpy()
                records.append(dict(mode=mode,arm=arm,delay=delay,alerts=int(use.sum()),
                     original_minute_catches=int(original[use].sum()),refined_minute_catches=int(low[use].sum()),
                     minute_difference_lower=None,minute_difference_upper=None,
                     newly_resolved_legacy_unknown=int(((~known)&(low==high)&use).sum()),
                     first_second_ambiguous=int((temporal&use).sum())))
    csv("alert-minute-versus-clock",pd.DataFrame(records))


if __name__=="__main__":
    main()
