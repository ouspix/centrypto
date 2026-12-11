"""Save frozen candle checks and the original settlement valuation for the missing orders."""
import json
import sys
import pandas as pd
from target_windows import STUDY, ROOT, OUT, HOUR, MIN, dataset, missing, dump, sha
sys.path.insert(0,str(STUDY))
import strict_dense as st

def main():
    df=dataset()
    need=missing(df)
    book=st.paired.prepare(min(t for _,t in need)-2*HOUR,max(t for _,t in need)+HOUR)
    want=pd.DataFrame(sorted({(t//(5*MIN)*(5*MIN),s) for s,t in need}),columns=["origin","symbol"])
    five=st.prints.aggregates(want)
    official=st.prints.official_values()
    bars=[]
    for s,t in need:
        key=(t//(5*MIN)*(5*MIN),s)
        def vals(x):return None if x is None else list(map(float,x))
        bars.append(dict(symbol=s,minute=t,minute_candle=vals(book.ohlcv(s,t)),five=vals(five.get(key)),
                         independent_five=vals(official.get(key))))
    factors=[]
    for r in df.drop_duplicates(["symbol","origin","horizon"]).itertuples():
        t=r.origin+r.horizon*MIN
        if not ((r.symbol,r.origin) in need or (r.symbol,t) in need):continue
        samples=[book.funding_factor(r.symbol,r.origin+a,t+b) for a in (2000,MIN-1) for b in (0,MIN-1)]
        assert all(v==samples[0] for v in samples)
        factor,n=samples[0]
        factors.append(dict(symbol=r.symbol,origin=r.origin,factor=float(factor),settlements=int(n)))
    dump(OUT/"context.json",dict(minutes=bars,factors=factors))
    print("funding and candle context",len(bars),len(factors),flush=True)

if __name__=="__main__":main()
