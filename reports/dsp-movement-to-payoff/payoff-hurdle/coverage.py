"""Audit exposure, source availability and the frozen split boundaries."""
import json

import numpy as np
import pandas as pd

from experiment import ar,EVID,FOLDS,H,MIN,PANEL,RUN,grid
from target_tools import digest

def main():
    seal=json.loads((EVID/"split.json").read_bytes())
    assert seal["panel"]==digest(PANEL) and seal["clock_grid"]==digest(RUN/"clock-grid.csv.gz")
    clock,testing=grid()
    archive=np.load(PANEL)
    original=archive["target"][...,0]
    t=archive["t"]
    feature_eligible=archive["mask"]
    cancelled=archive["cancel"]
    coverage=[]
    trading=[]
    for fold,(start,blocks) in FOLDS.items():
        fit=feature_eligible & (t[:,None,None]+(H+1)*MIN<=start)
        known=fit & np.isfinite(original)
        last=(t[:,None]+(H+1)*MIN)[known.any(axis=1)].max()
        assert last<=start
        coverage.append(dict(fold=fold,clocks=int(known.any((1,2)).sum()),
             known_coin_horizons=int(known.sum()),cancels=int((known&cancelled[...,None]).sum()),
             unidentified=int(fit.sum()-known.sum()),consumed_end_utc=pd.Timestamp(last,unit="ms",tz="UTC"),
             test_start_utc=pd.Timestamp(start,unit="ms",tz="UTC")))
        for period,end in blocks:
            b=clock.period.eq(period).to_numpy()
            use=testing["mask"][b]
            z=clock.loc[b]
            maturity=z.origin.to_numpy()[:,None]+(H+1)*MIN<=end
            assert not (use&~maturity[:,None,:]).any()
            assert z.common_block.sum()%10==0
            for i,coin in enumerate(ar.COINS):
                for j,h in enumerate(H):
                    trading.append(dict(period=period,coin=coin,horizon=h,minutes=len(z),
                        immature=int((~maturity[:,j]).sum()),eligible=int(use[:,i,j].sum()),
                        common_eligible=int((z.common_block.to_numpy()&use[:,i,j]).sum()),
                        original_eligible=int((z.original.to_numpy()&use[:,i,j]).sum())))
            start=end
    pd.DataFrame(coverage).to_csv(EVID/"training-support.csv",index=False)
    pd.DataFrame(trading).to_csv(EVID/"feature-coverage.csv",index=False)
    print("Causal maturity and original/shared clock counts verified for all folds.",flush=True)
if __name__=="__main__":main()
