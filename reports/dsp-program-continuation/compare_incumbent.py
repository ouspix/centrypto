"""Check one q80 target against the same frozen historical predictions and outcomes."""
import numpy as np
import pandas as pd
from common import OUT,RT,DAY,blocks,attempt,panel
from cheap import pin

def run():
    p=panel()
    base=RT/"zip-extension/predictions"
    splits=np.load(RT/"five-minute-14/indices.npz")
    labels=np.load(OUT/"targets.npy",mmap_mode="r")[:,:,1]
    fits=[]
    for stage in ("discovery","confirmation","reserve"):
        ix=splits[stage]
        o=np.repeat(p["origin"][ix],len(p["coins"]))
        asset=np.tile(np.arange(len(p["coins"])),len(ix))
        arr={"origin":o,"asset":asset,"y_ref":labels[ix].ravel()}
        for name in ("current","stack-filtered-gru","recent-volatility"):
            arr[name]=np.load(base/name/(stage+".npz"))["risk"][:,:,1].ravel()
        fits.append(pd.DataFrame(arr))
    frozen=pd.concat(fits,ignore_index=True)
    t=pd.concat([pd.read_parquet(x,filters=[("arm","in",["core","joint","recent_volatility"])]) for x in sorted((OUT/"modalities").glob("*.parquet"))],ignore_index=True)
    x=t.merge(frozen,on=["origin","asset"],validate="many_to_one").dropna(subset=["loss","y_ref","current","stack-filtered-gru"])
    np.testing.assert_allclose(x.y,x.y_ref,rtol=0,atol=1.e-6)
    records=[]
    for arm,g in x.groupby("arm"):
        for comparator in ("current","stack-filtered-gru","recent-volatility"):
            diff=pin(g.y_ref,g[comparator],.8)-g.loss
            daily=diff.groupby(g.origin//DAY).mean()
            d=blocks(daily.reindex(range(int(daily.index.min()),int(daily.index.max())+1)).to_numpy())
            records.extend(dict(arm=arm,comparator=comparator,n=len(g),days=len(daily),gain=daily.mean(),**s) for s in d)
    pd.DataFrame(records).to_csv(OUT/"incumbent-q80.csv",index=False)

if __name__=="__main__":
    with attempt("INCUMBENT_Q80"):
        run()
