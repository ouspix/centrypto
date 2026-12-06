"""Admit an independently verified hour or a fully verified frozen first-hit minute."""
import numpy as np
import pandas as pd
from plan import KEY, MIN, OUT, PERIOD
from adjudicate import GOOD, assessment, load_day, native_values, official_values, signature, verified_file
from exact_replay import validate
from hours import DEST, HOUR


def hour_slices(day, validated):
    records=validated[(validated.date==day)&validated.state.eq("verified")]
    if records.empty:
        return {},set()
    path=DEST/f"{day}.parquet"
    dig=records.digest.unique()
    assert len(dig)==1
    df=verified_file(path,dig[0])
    accepted=set(zip(records.hour,records.symbol))
    return {k:g for k,g in df.groupby(["origin","coin"]) if (k[0]//HOUR*HOUR,k[1]) in accepted},accepted


def main():
    w=pd.read_parquet(OUT/"windows.parquet")
    base=pd.concat([pd.read_parquet(OUT/f"amendments-{k}.parquet") for k in ("early","late")],ignore_index=True)
    incomplete=base[~base.accepted]
    subset=w.merge(incomplete[KEY],on=KEY,validate="one_to_one")
    approved=pd.read_parquet(DEST/"validated.parquet")
    native=native_values(subset)
    official=official_values()
    rows=[]
    for day,part in subset.groupby("date"):
        sources=load_day(day,part)
        hours,admitted=hour_slices(day,approved)
        for r in part.itertuples():
            key=(r.origin,r.symbol)
            mins=native[r.origin,r.asset]
            candidates=[]
            for src in sources.get(key,[]):
                name,dig,t,_,offset=src
                # A known first-hit minute has its own independent proof even when other minutes differ.
                mask=int(r.first_hit_mask)
                if mask in (1,2,4,8,16) and offset is None:
                    i=mask.bit_length()-1
                    m=t[t.event_ms.between(r.origin+i*MIN,r.origin+(i+1)*MIN-1)]
                    method,data=validate(r,m,mins,official.get(key),only_minute=i)
                    if method in GOOD:
                        candidates.append((name,dig,"verified_singleton_minute",data))
                if (r.origin//HOUR*HOUR,r.symbol) in admitted and name=="reservoir" and key in hours:
                    ht=hours[key]
                    if t.empty or len(ht)!=len(t):
                        continue
                    ti,tp=signature(t); hi,hp=signature(ht)
                    if not np.array_equal(ti,hi) or not np.array_equal(tp,hp):
                        continue
                    method,data=assessment(r,(name,dig,t,True,None),mins,official.get(key),None)
                    if method in GOOD:
                        candidates.append((name,dig,"official_hour_count_ohlcv_verified",data))
            if not candidates:
                continue
            stamps={c[3]["exact_ms"] for c in candidates}
            sides={c[3]["side"] for c in candidates if c[3]["side"] in ("up","down")}
            if len(stamps)!=1 or len(sides)>1 or (r.side in ("up","down") and sides and r.side not in sides):
                continue
            previous=incomplete[(incomplete.origin==r.origin)&(incomplete.asset==r.asset)].iloc[0]
            if previous.method=="conflicting_validated_native_trades":
                # Never override a prior disagreement with a subset of its original sources.
                continue
            name,dig,method,data=candidates[0]
            rows.append(dict(origin=r.origin,asset=r.asset,symbol=r.symbol,date=r.date,old_status=r.status,
                source=name,source_digest=dig,method=method,accepted=True,
                checks="|".join(s+":"+m for s,_,m,_ in candidates),**data))
    df=pd.DataFrame(rows)
    df.to_parquet(OUT/"supplement.parquet",index=False)
    print(df.groupby(["source","method"]).size(),flush=True)


if __name__=="__main__":
    main()
