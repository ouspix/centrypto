"""Matched masked-outage validation using the accepted projection implementation."""
import numpy as np
import pandas as pd

from audit_common import OUT,PARITY,RT,ZIP,TABLE,DAY,MIN,Q,ladder,pq,avg_loss,cut_array,write_csv,score_dates,replay
from history import load_panel

SEED=271828
REPLICATES=5
KNOWN_INACTIVE_CUTOFF=replay.DEC


def find_events(t0,native):
    ok=native["available_at"]>0
    events={}
    for j in range(ok.shape[1]):
        d=np.diff(np.r_[False,~ok[:,j],False].astype(int))
        for lo,hi in zip(np.flatnonzero(d==1),np.flatnonzero(d==-1)):
            if (t0+lo*MIN<replay.MAY or t0+hi*MIN>=KNOWN_INACTIVE_CUTOFF or lo==0 or hi==len(ok)):
                continue
            events.setdefault(lo,[]).append((j,hi-lo))
    return events


def match(t0,p,native,donor,events,rep):
    rng=np.random.default_rng(SEED+rep)
    shape=native["close"].shape
    locked=np.zeros(shape,dtype=bool)
    missing=np.zeros(shape,dtype=bool)
    owner=np.full(shape,-1,dtype=np.int32)
    order=np.array(list(events))
    rng.shuffle(order)
    start=(replay.MAY-t0)//MIN+65
    end=(replay.DEC-t0)//MIN-65
    possible=np.arange(start,end)
    times=t0+np.arange(shape[0])*MIN
    month0=pd.to_datetime(times,unit="ms",utc=True).month.to_numpy()
    session=(times//(360*MIN))%4
    prefix=np.vstack([np.zeros((1,shape[1]),np.int32),np.cumsum(native["available_at"]<=0,axis=0,dtype=np.int32)])
    dpre=np.vstack([np.zeros((1,shape[1]),np.int32),np.cumsum(~np.isfinite(donor["close"]),axis=0,dtype=np.int32)])
    vol=np.log1p(p["vol"])
    linked=[]
    volm=p["observed"][:,:,0]
    activity=p["values"][:,:,5]
    amask=p["observed"][:,:,5]
    offset=0
    for target in order[:1000]:
        spans=events[target]
        assets=np.asarray([j for j,_ in spans])
        lengths=np.asarray([k for _,k in spans])
        max_len=int(lengths.max())
        row=dict(replicate=rep,real_minute=t0+int(target)*MIN,n_assets=len(spans),n_minutes=int(lengths.sum()),
                 max_length=max_len,matched=False)
        ring=possible[(abs(month0[possible]-month0[target])<=1)&(session[possible]==session[target])&
                      (possible%5==target%5)&(possible!=target)&(possible+max_len+65<len(times))]
        if len(ring)>1024:
            ring=rng.choice(ring,1024,replace=False)
        lo=ring[:,None]-64
        hi=ring[:,None]+lengths+65
        good=((prefix[hi,assets]-prefix[lo,assets])==0).all(1)&((dpre[hi,assets]-dpre[lo,assets])==0).all(1)
        ring=ring[good]
        ti=max(0,(int(target)-1)//5)
        ri=(ring-1)//5
        use_vol=volm[ti,assets]
        use_activity=amask[ti,assets]
        metric=np.mean(abs(vol[ri[:,None],assets]-vol[ti,assets])*use_vol,axis=1)
        metric+=np.mean(abs(activity[ri[:,None],assets]-activity[ti,assets])*use_activity,axis=1)*.12
        metric+=np.mean((~volm[ri[:,None],assets])&use_vol | ((~amask[ri[:,None],assets])&use_activity),axis=1)
        metric+=.03*abs(month0[ring]-month0[target])
        for k in np.argsort(metric):
            i=int(ring[k])
            if metric[k]>1. or any(locked[i-64:i+n+65,j].any() for j,n in spans):
                continue
            assert not missing[i:i+max_len,assets].any()
            for j,n in spans:
                missing[i:i+n,j]=True
                owner[i:i+n,j]=offset
                locked[i-64:i+n+65,j]=True
            row.update(matched=True,episode=offset,hidden_minute=t0+i*MIN,distance=metric[k],
                        match_month=int(month0[i]),real_month=int(month0[target]),
                        vol_features=int(use_vol.sum()),activity_features=int(use_activity.sum()))
            offset+=1
            break
        linked.append(row)
    return missing,owner,pd.DataFrame(linked)


def strip(native,hide):
    a={k:v.copy() for k,v in native.items()}
    for k in replay.OHLC:
        a[k][hide]=np.nan
    a["available_at"][hide]=0
    return a


def oracle(native,aggregate):
    valid=(native["available_at"].reshape(-1,5,14)>0).all(axis=1)
    raw={k:native[k].reshape(-1,5,14) for k in replay.OHLC}
    for tag,q in [("open",raw["open"][:,0]),("close",raw["close"][:,-1]),
                  ("high",raw["high"].max(axis=1)),("low",raw["low"].min(axis=1))]:
        valid &= np.isclose(q,aggregate[tag],rtol=1e-10,atol=1e-12)
    return dict(aggregate,official=valid)


def joined_rv():
    out=[]
    for tag,_,b,c in TABLE:
        f=ladder(tag,"rv60").set_index(["origin","asset","arm"])
        tree=f.xs("tree",level="arm").query("outcome_known").reset_index()
        ids=pd.MultiIndex.from_frame(tree[["origin","asset"]])
        base=f.xs("recent_volatility",level="arm").reindex(ids)
        tree[["r0","r1","r2"]]=base[["q0","q1","q2"]].to_numpy()
        out.append(tree)
    z=pd.concat(out,ignore_index=True)
    har=pd.read_parquet(replay.RT/"program-20261203/har-rv-opportunities.parquet").set_index(["origin","asset"])
    z[["h0","h1","h2"]]=har.reindex(pd.MultiIndex.from_frame(z[["origin","asset"]]))[["q0","q1","q2"]].to_numpy()
    return z


def rv_path(x,first,coin,cut,changed):
    start=x["open"][first,coin]
    prior=np.log(start)
    ok=np.isfinite(prior)
    sq=np.zeros((len(first),4))
    was_proxy=np.zeros(len(first),dtype=bool)
    for k in range(60):
        i=first+k
        p=np.log(x["close"][i,coin])
        now=changed[i,coin]
        ok&=(x["available_at"][i,coin]>0)&(x["available_at"][i,coin]<cut)
        pos=np.select([now&~was_proxy,now&was_proxy,~now&was_proxy],[0,1,2],default=3)
        sq[np.arange(len(i)),pos]+=(p-prior)**2*1e8
        prior=p
        was_proxy=now
    return np.where(ok, np.sqrt(sq.sum(1)),np.nan),sq


def touched(ix,coin,owners,window):
    found=np.full(len(ix),-1,dtype=np.int32)
    for k in range(window):
        here=owners[ix+k,coin]
        new=(found<0)&(here>=0)
        found[new]=here[new]
    return found


def rv_scores(f,t0,native,modes,owner):
    first=((f.origin.to_numpy()-t0)//MIN+1).astype(int)
    coin=f.asset.to_numpy(dtype=int)
    e=touched(first,coin,owner,60)
    use=e>=0
    z=f.loc[use,["origin","asset","fold","y","high_vol"]].copy()
    i,j=first[use],coin[use]
    cut=cut_array(z)
    z["episode"]=e[use]
    truth,before=rv_path(native,i,j,cut,owner>=0)
    np.testing.assert_allclose(truth,z.y.to_numpy(),rtol=1.5e-7,atol=2e-6)
    ret=[]
    for mode,x,filled in modes:
        yr,sq=rv_path(x,i,j,cut,filled)
        g=z.copy()
        g["scenario"]=mode
        g["native_y"],g["proxy_y"]=truth,yr
        for k,key in enumerate(("entry","interior","return","other")):
            g[key+"_sq_delta"]=sq[:,k]-before[:,k]
        pred=f.loc[use,["q0","q1","q2"]].to_numpy()
        g["tree_native"],g["tree_proxy"]=avg_loss(truth,pred),avg_loss(yr,pred)
        for ref,cols in [("recent",["r0","r1","r2"]),("har",["h0","h1","h2"])]:
            q=f.loc[use,cols].to_numpy()
            r=g.copy()
            r["ref"]=ref
            r["native_gain"]=avg_loss(truth,q)-g.tree_native
            r["proxy_gain"]=avg_loss(yr,q)-g.tree_proxy
            ret.append(r)
    return pd.concat(ret,ignore_index=True)


def timing_truth(f,p,t0,x,aggregate):
    ii=(f.origin.to_numpy()-t0)//MIN
    j=f.asset.to_numpy()
    past=aggregate["close"][ii//5-1,j]
    past_clock=aggregate["available_at"][ii//5-1,j]
    vol=np.load(ZIP/"vol.npy",mmap_mode="r")
    vol=vol[np.searchsorted(p["origin"],f.origin.to_numpy()),j]
    cut=f.stage.map({k:v["end_ms"] for k,v in __import__("json").loads((RT/"five-minute-14/splits.json").read_text())["partitions"].items()}).to_numpy()
    i=ii[:,None]+np.arange(5)
    valid=(past_clock<=f.origin.to_numpy()+1000)&np.isfinite(past)
    clock=x["available_at"][i,j[:,None]]
    valid&=((clock>0)&(clock<cut[:,None])).all(1)
    h=x["high"][i,j[:,None]]
    l=x["low"][i,j[:,None]]
    hit=(np.maximum(np.log(h/past[:,None]),np.log(past[:,None]/l))*1e4>=vol[:,None])
    return np.where(valid,np.where(hit.any(1),hit.argmax(1)+1,6),-1)


def timing_score(f,p,t0,native,aggregate,modes,owner):
    ii=(f.origin.to_numpy()-t0)//MIN
    jj=f.asset.to_numpy()
    event=touched(ii,jj,owner,5)
    z=f.loc[event>=0].copy()
    z["episode"]=event[event>=0]
    expected=np.load(ZIP/"path-risk/outcomes.npz")["barrier"]
    old=expected[np.searchsorted(p["origin"],z.origin.to_numpy()),z.asset.to_numpy()]
    truth=timing_truth(z,p,t0,native,aggregate)
    verified=(truth>0)&(truth==old)
    z=z.loc[verified].copy()
    truth=truth[verified]
    arms=["current","specialized"]
    pred={k:z[[k+str(j) for j in range(5)]].to_numpy() for k in arms}
    def loss(y,a):
        observed=y[:,None]<=np.arange(1,6)
        return np.mean((a-observed)**2,axis=1)
    z["native_gain"]=loss(truth,pred["current"])-loss(truth,pred["specialized"])
    result=[]
    for mode,x,mask in modes:
        new=timing_truth(z,p,t0,x,aggregate)
        proxy=np.where(new>0,loss(new,pred["current"])-loss(new,pred["specialized"]),np.nan)
        result.append(z[["origin","asset","episode","native_gain"]].assign(scenario=mode,ref="calibrated_incumbent",
                      native_y=truth,proxy_y=np.where(new>0,new,np.nan),proxy_gain=proxy))
    return pd.concat(result,ignore_index=True)


def summary(z,trans):
    z=z.merge(trans.loc[trans.matched,["replicate","episode","max_length","n_assets","hidden_minute"]],on=["replicate","episode"],validate="many_to_one")
    z["change"]=z.proxy_gain-z.native_gain
    z["absolute_target_error"]=abs(z.proxy_y-z.native_y)
    z["bias"]=z.proxy_y-z.native_y
    z["sign_flip"]=np.where(z.proxy_gain.notna(),np.sign(z.proxy_gain)!=np.sign(z.native_gain),np.nan)
    z["any_hit_disagree"]=np.where((z.target=="timing")&z.proxy_y.notna(),(z.native_y<6)!=(z.proxy_y<6),np.nan)
    z["exact_minute_disagree"]=np.where((z.target=="timing")&z.proxy_y.notna(),z.native_y!=z.proxy_y,np.nan)
    z["duration"]=pd.cut(z.max_length,[0,1,5,15,60,np.inf]).astype(str)
    z["anchor_bucket"]=pd.cut(z.anchor_age,[-1,1,5,15,60,np.inf]).astype(str)
    pq(z,OUT/"masked-opportunities.parquet")
    compact=[]
    metrics=["native_gain","proxy_gain","change","absolute_target_error","bias","sign_flip","any_hit_disagree","exact_minute_disagree","entry_sq_delta","interior_sq_delta","return_sq_delta","other_sq_delta"]
    for (target,ref,scenario),v in z.groupby(["target","ref","scenario"]):
        groups=[("all","all",v)]
        for col in ("asset","duration","anchor_bucket","replicate","n_assets"):
            groups += [(col,k,g) for k,g in v.groupby(col,dropna=False)]
        for dim,k,s in groups:
            g=s[s.proxy_y.notna()]
            ep=g.groupby(["replicate","episode"])[metrics].mean()
            d=ep.mean().to_dict()
            rec=dict(target=target,ref=ref,scenario=scenario,group=dim,value=k,rows=len(s),pairs=len(g),episodes=len(ep),**d)
            if dim=="all" and len(ep):
                dates=g.groupby(["replicate","episode"]).hidden_minute.first()//DAY
                day=ep.change.groupby(dates).agg(["sum","size"])
                day=day.reindex(np.arange(day.index.min(),day.index.max()+1),fill_value=0)
                total=day["sum"].to_numpy()
                count=day["size"].to_numpy()
                # Resample synchronized calendar blocks, carrying each day's
                # total signed change and episode count together.
                rng=np.random.default_rng(20261203)
                for size in (3,7,14):
                    begin=rng.integers(len(count),size=(1999,(len(count)+size-1)//size))
                    ix=((begin[:,:,None]+np.arange(size))%len(count)).reshape(1999,-1)[:,:len(count)]
                    den=count[ix].sum(axis=1)
                    episode=total[ix].sum(axis=1)[den>0]/den[den>0]
                    rec[f"change_{size}d_low"],rec[f"change_{size}d_high"]=np.quantile(episode,[.025,.975])
                    good=count>0
                    equal_day=np.divide(total,count.clip(1))
                    n_days=good[ix].sum(axis=1)
                    draws=equal_day[ix].sum(axis=1)[n_days>0]/n_days[n_days>0]
                    rec["equal_day_change"]=equal_day[good].mean()
                    rec[f"equal_day_{size}d_low"],rec[f"equal_day_{size}d_high"]=np.quantile(draws,[.025,.975])
                rec["episode_ranking_reversal"]=(np.sign(ep.native_gain)!=np.sign(ep.proxy_gain)).mean()
            compact.append(rec)
    write_csv("masked-summary",pd.DataFrame(compact))
    group=trans.groupby("replicate").agg(sampled=("matched","size"),matched=("matched","sum"))
    write_csv("masked-match-coverage",group.reset_index())


def main():
    from history import features
    p=load_panel()
    p["signed"],p["vol"],p["direction_reason"]=features(p)
    t0,native,aggregate=replay.tape(p)
    # The locked truth array is never passed to project. Oracle aggregates are used solely
    # by the separately labeled aggregate sensitivity.
    donor=replay.donor_matrix(t0,native["close"].shape,p["coins"])
    verified_native_aggregate=oracle(native,aggregate)
    events=find_events(t0,native)
    real=pd.DataFrame([dict(real_minute=t0+int(i)*MIN,n_assets=len(z),n_minutes=sum(n for _,n in z),max_length=max(n for _,n in z))
                       for i,z in events.items()])
    pq(real,OUT/"real-gap-inventory.parquet")
    rv=joined_rv()
    five=pd.read_parquet(PARITY/"five-intrabar-predictions.parquet",filters=[("target","==","time-to-one-vol-barrier")])
    pieces=[]; mats=[]
    for r in range(REPLICATES):
        mask,owner,m=match(t0,p,native,donor,events,r)
        observed=strip(native,mask)
        assert not observed["available_at"][mask].any()
        x,filled,last=replay.project(t0,observed,donor)
        # Exclude legacy genuine gaps from the outcome changes in the masking test.
        other=filled&~mask
        for k in x:
            x[k][other]=observed[k][other]
        filled&=mask
        checked,reject,_,_=replay.consistent(observed,x,filled,aggregate)
        checked_oracle,reject_oracle,_,_=replay.consistent(observed,x,filled,verified_native_aggregate)
        modes=[("parity",x,filled),("locked_aggregate",checked,filled&~reject),
               ("native_aggregate_oracle",checked_oracle,filled&~reject_oracle)]
        rr=rv_scores(rv,t0,native,modes,owner).assign(replicate=r,target="rv60")
        ff=timing_score(five,p,t0,native,aggregate,modes,owner).assign(replicate=r,target="timing")
        for frame in (rr,ff):
            is_hidden=np.flatnonzero(mask.any(axis=1))
            end=np.searchsorted(is_hidden,0)
            age=np.where(filled,np.arange(len(filled))[:,None]-last,0)
            ww=pd.DataFrame(dict(episode=owner[mask],anchor_age=age[mask])).groupby("episode").anchor_age.max()
            frame["anchor_age"]=frame.episode.map(ww)
        pieces.extend([rr,ff])
        mats.append(m)
        print("masked replicate",r,int(m.matched.sum()),"of",len(m),"known opportunities",len(rr),len(ff),flush=True)
    z=pd.concat(pieces,ignore_index=True)
    m=pd.concat(mats,ignore_index=True)
    m.to_csv(OUT/"masked-episodes.csv",index=False)
    summary(z,m)


if __name__=="__main__":
    main()
