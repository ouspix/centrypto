"""Verify causal widths, outcome maturity, checkpoint replay, budgets and economics."""
import json
import numpy as np
import pandas as pd
import torch
from range_data import ar, base, WORK, EVID, HERE, HORIZONS, energy, variants, bars
from network import Warning, setup, reference_logits


def fixtures():
    base.check()
    rng=np.random.default_rng(42)
    price=np.exp(np.cumsum(rng.normal(0,.001,128)))
    hi=price*1.001;lo=price*.999
    c,span=energy((price,hi,lo))
    for h in HORIZONS:
        got=variants((c,span),h)
        expected=(c[80-h:80].sum()+h*c[20:80].mean())/2
        np.testing.assert_allclose(got[2][80],expected)
        pert=price.copy();pert[80:]*=1.5
        changed=variants(energy((pert,pert*1.001,pert*.999)),h)
        for before,after in zip(got,changed):
            np.testing.assert_array_equal(before[:81],after[:81])
    flat=price.copy();flat[70:80]=flat[69]
    fast,_,blend,_=variants(energy((flat,flat,flat)),5)
    assert fast[80]==0 and blend[80]>0
    missing=c.copy();missing[20:35]=np.nan
    assert np.isfinite(variants((missing,span),5)[2][80])
    missing[35]=np.nan
    assert np.isnan(variants((missing,span),5)[2][80])
    missing=c.copy();missing[79]=np.nan
    assert np.isnan(variants((missing,span),5)[2][80])
    _,gap=energy((np.array([100.,110.]),np.array([100.,112.]),np.array([100.,109.])))
    np.testing.assert_allclose(gap[1],np.log(112/109)**2/(4*np.log(2))+np.log(109/100)**2)


def run():
    fixtures()
    width=np.load(WORK/"width.npy",mmap_mode="r")
    pred=np.load(WORK/"historical-probabilities.npy",mmap_mode="r")
    method=json.loads((EVID/"choice.json").read_text())["method"]
    assert method=="close_blend", "Review the independent direct calculation for a different selected method"
    rng=np.random.default_rng(42)
    for coin in range(len(ar.COINS)):
        close=bars(coin)[0]
        for hidx,h in enumerate(HORIZONS):
            idx=np.flatnonzero(np.isfinite(width[:,coin,hidx]))
            for t in rng.choice(idx,12,replace=False):
                r=np.diff(np.log(close[t-61:t]))
                expected=5*np.sqrt((np.sum(r[-h:]**2)+h*np.nanmean(r**2))/2)
                np.testing.assert_allclose(width[t,coin,hidx],expected,rtol=2e-6)
    device=setup();net=Warning().to(device)
    for stage in ("historical","final"):
        ck=torch.load(EVID/(stage+".pt"),map_location="cpu",weights_only=True)
        assert ck["train_end_exclusive"]==dict(historical=ar.DEV,final=ar.END)[stage]
        assert ar.digest(EVID/(stage+".pt"))==json.loads((EVID/(stage+".json")).read_text())["checkpoint"]
        net.load_state_dict(ck["state"]);net.eval()
        for clock in (ar.JUNE,ar.PIVOT):
            i=ar.ix(clock);offset=ar.ix(ar.DEV) if stage=="historical" else 0
            a=offset+(i-offset)//512*512;b=a+512;w=width[a:b]
            logits=reference_logits(w,ar.read("recent")[a:b],ck["profile"])
            inputs=(ar.read("x")[a:b],ar.read("eligible")[a:b],np.log(np.where(np.isfinite(w),w,1)),logits)
            with torch.inference_mode():
                y=net(*(torch.as_tensor(np.array(v),device=device) for v in inputs)).sigmoid().cpu().numpy()
            mask=np.isfinite(w);assert np.isfinite(y[mask]).all()
            if stage=="historical":
                expected=pred[a-offset:b-offset,...,0]
                np.testing.assert_allclose(y[mask],expected[mask],atol=2e-6)
    matched=pd.read_csv(EVID/"matched-by-coin.csv")
    assert matched.groupby(["period","horizon","coin"]).issued.nunique().eq(1).all()
    assert (matched.hits<=matched.known).all() and (matched.known+matched.unknown==matched.issued).all()
    ledger=pd.read_parquet(WORK/"alerts.parquet")
    for _,g in ledger.groupby(["coin","horizon"]):
        assert (np.diff(np.sort(g.origin))>=60*ar.MIN).all()
    summary=[]
    for period,a,b in (("early",ar.JUNE,ar.PIVOT),("late",ar.PIVOT,ar.END)):
        for ix,h in enumerate(HORIZONS):
            scores=pred[(a-ar.DEV)//ar.MIN:(b-ar.DEV)//ar.MIN,:,ix,0]
            take=ledger[(ledger.period==period)&(ledger.horizon==h)].probability
            summary.append(dict(period=period,horizon=h,eligible=np.isfinite(scores).sum(),
                      max_all=float(np.nanmax(scores)),clocks_coin_at_20=(scores>=.20).sum(),
                      max_issued=float(take.max()),issued_at_20=(take>=.20).sum()))
    pd.DataFrame(summary).to_csv(EVID/"confidence-range.csv",index=False)
    sample=json.loads((EVID/"lit.json").read_text())
    i=ar.ix(sample["origin"]);j=ar.COINS.index("LIT")
    _,hi,lo=bars(j);close=bars(j)[0]
    c=np.load(WORK/"outcome.npy",mmap_mode="r");five=c[i,j,0].item()
    case=dict(new_touch_code=five,anchor=float(close[i-1]),
              bars_complete=bool(np.all(np.isfinite(hi[i:i+5]+lo[i:i+5]))),
              largest_observed_up_pct=float(100*(np.nanmax(hi[i:i+5])/close[i-1]-1)),
              largest_observed_down_pct=float(100*(1-np.nanmin(lo[i:i+5])/close[i-1])))
    ar.savej(EVID/"lit-outcome.json",case)
    sc=pd.read_csv(EVID/"trading.csv")
    assert (sc.priced+sc.unknown+sc.no_entry==sc.alerts).all() and sc.blocked.eq(0).all()
    np.testing.assert_allclose(sc.known_net,sc.gross-sc.slippage-sc.fees+sc.funding,atol=1e-7)
    assert sc.full_return_pct.isna().equals(sc.unknown>0)
    prov=json.loads((EVID/"execution.json").read_text())
    for key,sha in prov["outputs"].items():assert ar.digest(WORK/(key+".parquet"))==sha
    records=dict(fixtures="passed",direct_width_checks=14*4*12,checkpoint_replays=4,
        matched_budgets=len(matched)//3,trading_rows=len(sc),historical_warning_records=len(ledger))
    ar.savej(EVID/"checks.json",records)
    paths=sorted(p for p in EVID.iterdir() if p.is_file() and p.name!="manifest.json")
    paths+=sorted(HERE.glob("*.py"))+[HERE/"run.sh",HERE/"PROTOCOL.md"]
    runtime=[WORK/f for f in ("width.npy","outcome.npy","historical-probabilities.npy","alerts.parquet","pairs.parquet","legs.parquet")]
    ar.savej(EVID/"manifest.json",{str(f.relative_to(ar.ROOT)):ar.digest(f) for f in paths+runtime})
    print(records,flush=True)


if __name__=="__main__":
    run()
