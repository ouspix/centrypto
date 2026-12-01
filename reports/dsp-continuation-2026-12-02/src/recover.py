"""Recover exact saved evidence and reconstruct the unsaved barrier fit from eligible rows."""
from shared import *
from components import calibrate_hits,hit_controls,features,load_net,recurrent
import shutil,pandas as pd,joblib,torch
from sklearn.ensemble import HistGradientBoostingClassifier
from dataclasses import replace
def main():
    frozen=W/'frozen'
    if (E/'size-registration.json').exists():raise RuntimeError('Registered artifacts are immutable')
    manifest=read(Z/'manifest.json')
    assert sha(Z/'manifest.json')==read(Z/'completion.json')['payload']['manifest_sha256']
    mismatch=[name for name,h in manifest['files'].items() if not (ROOT/name).is_file() or sha(ROOT/name)!=h]
    assert not mismatch,mismatch
    original=ROOT/'reports/dsp-five-minute-2026-12-01'
    adjacent={'forecast-comparisons.csv':'results/replication.csv','intrabar-intervals.csv':'path-risk/intervals.csv','november-repair.csv':'results/gap-sensitivity.csv','execution-scenarios.csv':'results/execution-diagnostic.csv','volatility-regimes.csv':'results/regimes.csv'}
    for dest,src in adjacent.items():assert sha(original/dest)==sha(Z/src)
    p=Panel.load(Z/'panel');s=splits();vol=np.load(Z/'vol.npy',mmap_mode='r')
    tab=np.load(Z/'tabular.npy',mmap_mode='r')
    with np.load(Z/'path-risk/outcomes.npz') as data:delay=data['barrier'];receipts=data['receipts'][:,:,1]
    def pathmask(st):
        r=s[st];end=read(P/'splits.json')['partitions'][st]['end_ms']
        return p.active[r]&(delay[r]>=1)&(receipts[r]<end)
    tr=s['train'];m=pathmask('train')
    model=HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,early_stopping=False,random_state=7).fit(tab[tr][m].astype('float32'),delay[tr][m])
    assert np.array_equal(model.classes_,np.arange(1,7))
    joblib.dump(model,frozen/'barrier.joblib')
    tu=s['tune'];m=pathmask('tune');current=prior_forecasts('tune')['risk']
    cal={}
    for n,z in [('vol',vol[tu]),('existing',current[:,:,0]/vol[tu])]:
        cal[n+'_edges'],cal[n+'_cdf']=calibrate_hits(z[m],delay[tu][m])
    err=(abs(p.targets[tu,:,0])[:,:,None]-current)/vol[tu,:,None];m=mask(p,tu,'tune')
    cal['static']=np.stack([[np.quantile(err[:,a,j][m[:,a]],lev) for j,lev in enumerate(Q)] for a in range(m.shape[1])])
    cal['highvol']=np.quantile(vol[tr],.75,axis=0)
    # Development-only policy thresholds. All arms use the identical signed entry signal.
    r=s['discovery'];m=mask(p,r,'discovery');current=prior_forecasts('discovery')
    signals=p.active[r]&(abs(current['ret'][:,:,1])>14)
    with np.load(Z/'predictions/stack-filtered-gru/discovery.npz') as z:candidate=z['risk']
    with np.load(Z/'predictions/recent-volatility/discovery.npz') as z:vr=z['risk']
    for n,q in [('candidate',candidate),('existing',current['risk']),('vol',vr)]:
        cal['cut_'+n]=np.array([np.quantile(q[:,a,1][p.active[r,a]],.75) for a in range(q.shape[1])])
    cal['exposure']=np.where(candidate[:,:,1]>=cal['cut_candidate'],.5,1.)[signals].mean()
    np.savez(frozen/'calibration.npz',**cal)
    shutil.copyfile(Z/'fits/gru-antialias/weights.pt',frozen/'gru.pt')
    shutil.copyfile(F/'frozen/five-minute-factorial/preprocessing.npz',frozen/'preprocessing.npz')
    scores=[];ledger=ResearchLedger(H/'full-history/research-ledger.jsonl');ledger.entries()
    for st in ['confirmation','reserve']:
        r=s[st];m=mask(p,r,st);cur=prior_forecasts(st)['risk'];y=abs(p.targets[r,:,0])
        with np.load(Z/'predictions/gru-antialias'/f'{st}.npz') as z:blend=.75*cur+.25*z['risk']
        with np.load(Z/'predictions/stack-filtered-gru'/f'{st}.npz') as z:np.testing.assert_allclose(z['risk'][m],blend[m],rtol=2e-6,atol=1e-5)
        loss=stage_day(pin(y,cur)-pin(y,blend),m,p.times[r]);stored=pd.read_csv(Z/'results/daily.csv').query("model=='stack-filtered-gru' and target=='risk' and stage==@st").gain_current
        np.testing.assert_allclose(loss,stored,atol=2e-6)
        pm=pathmask(st);prob=model.predict_proba(tab[r][pm].astype('float32')).cumsum(1)[:,:5]
        controls=hit_controls(vol[r][pm],cur[:,:,0][pm],cal);truth=delay[r][pm,None]<=np.arange(1,6)
        day=np.broadcast_to(p.times[r,None]//DAY,pm.shape)[pm];daily=pd.DataFrame({n:((q-truth)**2).mean(1) for n,q in zip(['vol','current','specialized'],[*controls,prob])}).groupby(day).mean()
        prev=pd.read_csv(Z/'path-risk/daily.csv').query("target=='time-to-one-vol-barrier' and stage==@st")
        np.testing.assert_allclose(daily.values,prev[['vol','current','specialized']].values,atol=1e-8)
        np.savez_compressed(W/f'barrier-replay-{st}.npz',positions=np.flatnonzero(pm),cdf=prob.astype('float32'))
        scores.append(dict(stage=st,contract_times=int(m.sum()),size_gain=loss.mean(),relative_percent=100*loss.mean()/stage_day(pin(y,cur),m,p.times[r]).mean(),candidate_coverage=(y[m,None]<=blend[m]).mean(0).tolist(),path_n=int(pm.sum()),barrier_gain=(daily.current-daily.specialized).mean()))
    # Verify live feature assembly and checkpoint output on the end of a strictly historical prefix.
    torch.set_num_threads(2);torch.set_float32_matmul_precision('high')
    i=int(s['reserve'][350]);sl=slice(i-322,i+1)
    part=replace(p,**{k:getattr(p,k)[sl] for k in ('times','values','observed','ages','active','targets','target_mask','label_end')})
    views,sc,x=features(part,np.load(frozen/'preprocessing.npz'))
    np.testing.assert_allclose(sc[-1],vol[i],atol=1e-4);np.testing.assert_array_equal(x[-1],tab[i])
    q=recurrent(load_net(),views,part.active,len(part.times)-1)*sc[-1,:,None]
    with np.load(Z/'predictions/gru-antialias/reserve.npz') as z:
        delta=float(abs(q-z['risk'][350]).max())
    assert delta<.03,delta
    write(E/'recovery.json',dict(utc_ms=now(),sealed_files=len(manifest['files']),adjacent_sha256={k:sha(original/k) for k in adjacent},manifest_sha256=sha(Z/'manifest.json'),original_protocol_sha256=sha(F/'protocol.json'),checkpoint_max_absolute_difference_bps=delta,comparisons=scores,barrier_source='Original classifier and individual CDFs were not serialized. Refit exact class and train mask, re-created April controls, reproduced daily scores before freezing replacement.'))
if __name__=='__main__':main()

