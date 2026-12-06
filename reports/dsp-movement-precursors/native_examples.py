"""Extract and annotate the native minute paths for the fixed examples."""
import json

import numpy as np
import pandas as pd

from study_common import OUT, MIN, PERIOD, capacity, reference


def main():
    examples=pd.read_csv(OUT/"examples.csv")
    p=capacity.load_panel()
    t0,x,a=capacity.replay.tape(p)
    ref=reference().set_index(["origin","asset"],verify_integrity=True)
    records=[]
    traces=[]
    for e in examples.itertuples():
        bucket=e.origin//PERIOD*PERIOD
        base=ref.loc[(bucket,e.asset)]
        stage=base.stage
        point=dict(example=e.example,coin=p["coins"][e.asset].split(":")[-1],origin=e.origin,
                   stage=stage,decision=e.origin+1000,reference_band_bp=float(base.band_bp),
                   next_coin=p["coins"][int(e.alerted_asset)].split(":")[-1] if pd.notna(e.alerted_asset) else None)
        index=(e.origin-t0)//MIN
        has_cross=bool(e.cross_lo>=0)
        if has_cross:
            point.update(cross_lo=int(e.cross_lo),cross_hi=int(e.cross_hi),
                         minimum_lead_seconds=(e.cross_lo-e.origin-1000)/1000)
        px=x["close"][index-1,e.asset]
        point["displacement_at_decision"]=float(abs(10000*np.log(px/base.anchor_price)/base.band_bp))
        traces.append(point)
        for k in range(-2,6):
            i=index+k
            t=t0+i*MIN
            parent=t//PERIOD*PERIOD
            r=ref.loc[(parent,e.asset)] if (parent,e.asset) in ref.index else None
            if r is not None and r.stage!=stage:
                r=None
            offset=10000*np.log(r.anchor_price/base.anchor_price) if r is not None and r.anchor_price>0 else np.nan
            w=r.band_bp if r is not None else np.nan
            row=dict(example=e.example,minute=k,event_ms=t,receipt_ms=int(x["available_at"][i,e.asset]),
                     anchor_shift_bp=offset,upper_bp=offset+w,lower_bp=offset-w)
            for field in ("open","high","low","close"):
                value=x[field][i,e.asset]
                row[field]=value
                row[field+"_bp"]=10000*np.log(value/base.anchor_price) if value>0 else np.nan
            records.append(row)
    pd.DataFrame(records).to_csv(OUT/"example-native-candles.csv",index=False)
    (OUT/"example-notes.json").write_text(json.dumps(traces,indent=2)+"\n")
    print(f"Extracted {len(records)} archived native candle records",flush=True)


if __name__=="__main__":
    main()
