"""One exploratory hour, one activity tree and one conditional direction tree. No sweep."""
from shared import *
from minutes import MinuteTape
import pandas as pd,joblib
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits
def register_pilot():
    return register('hour-pilot',dict(objective='Does one signed-input conditional tree add side-specific information to activity-only competing barriers? One look at two exposed historical periods, no prospective status.',
        budget='One 60-minute horizon, one 4-class probability decomposition, one activity tree and one binary side tree with fixed depth/iterations. No recurrent challenger or tuning.',
        entry='Historical signal available by assumption boundary+1s, enter first subsequent full minute open at boundary+60s; close horizon exactly 60 minutes later. Fractional bookless price proxy.',
        threshold='Symmetric arithmetic distance from executable open: max(28 bp,1.5*sqrt(12)*trailing 5min vol in bp). 28bp = 14bp roundtrip scenario plus 14bp gross-to-net target beyond cost; no optimization.',
        classes='Upper first, lower first, neither, first-touch order unresolved (both in same native minute). Long favorable=upper, short favorable=lower. Gap before first known touch is separately missing, later missing minutes after a proved touch cannot change its order. Record decision and missing entry independently. Exclude horizons/receipts crossing stage boundary.',
        controls='Volatility/activity-only three-outcome tree with symmetric split of resolved directional probability; same tree with smoothed fit-only per-coin upper-first base rate. Signed-input binary tree changes only conditional side probability. All controls share the same eligibility, features available to the experiment and activity probabilities; signed challenger adds signed feature channels.',
        metrics='Primary four-class sum of squared probability errors, equal UTC days. Conditional side Brier and nonflat side accuracy given resolved first touch to isolate side information. Pair on same contracts and dates. Descriptive 7-UTC-day circular blocks with 19999 draws. Sharing long/short symmetry gives one underlying observation, no doubled sample. Previously inspected periods, economic edge requires later execution evidence.'))
def outcomes(tape,p,rows,scale,cut):
    ti,ai=np.nonzero(p.active[rows]);ri=rows[ti];o=p.times[ri]-1000;start=o+MIN;end=start+60*MIN
    idx=tape.ix(start);entry=tape.open[idx,ai];band=np.maximum(28,1.5*np.sqrt(12)*scale[ri,ai])/1e4
    hi=entry*(1+band);lo=entry*(1-band)
    status=np.full(len(ai),-9,dtype=np.int8);status[~np.isfinite(entry)]=-1;status[end>=cut]=-3
    for j in range(60):
        keep=np.flatnonzero(status==-9)
        if not len(keep):break
        ix=tape.ix(start[keep]+j*MIN);assets=ai[keep];high=tape.high[ix,assets];low=tape.low[ix,assets]
        ready=tape.available_at[ix,assets];missing=~np.isfinite(high+low+ready)|(ready>=cut)
        u=high>=hi[keep];d=low<=lo[keep]
        status[keep[missing]]=-2;status[keep[~missing & u & d]]=3
        status[keep[~missing & u & ~d]]=0;status[keep[~missing & d & ~u]]=1
    status[status==-9]=2
    return pd.DataFrame(dict(ri=ri,asset=ai,origin=o,entry_time=start,exit_deadline=end,entry=entry,width_bps=band*1e4,long_class=status,short_class=np.where(status==0,1,np.where(status==1,0,status))))
def run():
    reg=register_pilot();p=Panel.load(Z/'panel');ss=splits();vol=np.load(Z/'vol.npy',mmap_mode='r')
    tab=np.load(Z/'tabular.npy',mmap_mode='r');tape=MinuteTape(p);q={};inventory=[]
    for st in ('train','discovery','confirmation','reserve'):
        r=ss[st];cut=read(P/'splits.json')['partitions'][st]['end_ms'];f=outcomes(tape,p,r,vol,cut)
        f.to_parquet(W/'pilot'/f'{st}-events.parquet',index=False)
        inventory.append(dict(stage=st,scheduled=len(r)*len(p.asset_ids),active=len(f),missing_entry=int((f.long_class==-1).sum()),gap_before_resolution=int((f.long_class==-2).sum()),unmatured=int((f.long_class==-3).sum()),upper=int((f.long_class==0).sum()),lower=int((f.long_class==1).sum()),neither=int((f.long_class==2).sum()),ambiguous=int((f.long_class==3).sum())))
        q[st]=f[f.long_class>=0]
    def features(f):
        i=f.ri.to_numpy();a=f.asset.to_numpy();d=tab[i,a].astype('float32')
        act=np.column_stack([np.log1p(vol[i,a]),d[:,1],d[:,2],d[:,5:8],d[:,9:13],p.observed[i,a].mean(1),a])
        return act,d
    fit=q['train'];fa,fx=features(fit);labels=fit.long_class.to_numpy();valid=labels<2
    args=dict(max_iter=45,max_leaf_nodes=15,min_samples_leaf=160,l2_regularization=1,early_stopping=False,random_state=17)
    with threadpool_limits(limits=2):
        activity=HistGradientBoostingClassifier(**args).fit(fa,np.where(labels<2,0,labels-1))
        direction=HistGradientBoostingClassifier(**args).fit(fx[valid],(labels[valid]==0).astype(int))
        ac=fit.asset.to_numpy();prior=(np.bincount(ac[valid],weights=labels[valid]==0,minlength=14)+5)/(np.bincount(ac[valid],minlength=14)+10)
        joblib.dump((activity,direction,prior),W/'pilot/fit.joblib')
        aggregate=[];daily=[]
        for st in ('discovery','confirmation','reserve'):
            f=q[st];a,x=features(f);acp=activity.predict_proba(a);dirp=direction.predict_proba(x)[:,1];y=f.long_class.to_numpy();v=y<2
            day=f.origin.to_numpy()//DAY
            for name,side in [('symmetric',np.full(len(y),.5)),('coin-base-rate',prior[f.asset]),('side-tree',dirp)]:
                pred=np.column_stack([acp[:,0]*side,acp[:,0]*(1-side),acp[:,1:]])
                bs=((np.eye(4)[y]-pred)**2).sum(1)
                sd=(side[v]-(y[v]==0))**2;acc=np.where(side[v]==.5,.5,(side[v]>.5)==(y[v]==0))
                d=pd.Series(bs).groupby(day).mean();ds=pd.Series(sd).groupby(day[v]).mean();a0=pd.Series(acc).groupby(day[v]).mean()
                aggregate.append(dict(stage=st,model=name,scored=len(y),days=len(d),side_resolved=int(v.sum()),four_class_brier=d.mean(),side_brier=ds.mean(),side_accuracy=a0.mean()))
                daily.extend(dict(stage=st,model=name,day=int(k),brier=x,side_brier=ds.get(k)) for k,x in d.items())
                if name=='side-tree':np.savez_compressed(W/'pilot'/f'{st}-probabilities.npz',ri=f.ri,asset=f.asset,probs=pred.astype('float32'),long=y,short=f.short_class)
    df=pd.DataFrame(daily);diff=[]
    for st in ('confirmation','reserve'):
        for metric in ('brier','side_brier'):
            piv=df.query('stage==@st').pivot(index='day',columns='model',values=metric)
            for ref in ('symmetric','coin-base-rate'):
                gains=(piv[ref]-piv['side-tree']).dropna().to_numpy();n=len(gains)
                ix=(np.random.default_rng(20261202).integers(n,size=(19999,(n+6)//7))[:,:,None]+np.arange(7))%n
                lo,hi=np.quantile(gains[ix.reshape(len(ix),-1)[:,:n]].mean(1),[.025,.975])
                diff.append(dict(stage=st,metric=metric,control=ref,gain=gains.mean(),low=lo,high=hi))
    pd.DataFrame(inventory).to_csv(E/'pilot-coverage.csv',index=False);pd.DataFrame(aggregate).to_csv(E/'pilot-scores.csv',index=False);pd.DataFrame(diff).to_csv(E/'pilot-paired.csv',index=False)
    df.to_csv(W/'pilot/daily.csv',index=False)
if __name__=='__main__':run()

