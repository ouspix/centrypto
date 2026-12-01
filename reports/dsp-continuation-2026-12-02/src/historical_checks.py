from shared import *
import pandas as pd
def main():
    report=[];stage='reserve';p=Panel.load(Z/'panel');r=splits()[stage];mask0=mask(p,r,stage)
    for name,parent in [('before_repair',H/'post-july-frozen'),('strict_minute',H/'november-gap/strict'),('corrected',H/'november-gap/boundary')]:
        with np.load(parent/'forecasts.npz') as z:
            times=z['times'];m=z['scored'];actual=z['actual'];date=times//DAY
            gap=(date>=int(pd.Timestamp('2026-11-18').timestamp()//86400))&(date<int(pd.Timestamp('2026-11-27').timestamp()//86400))
            for k,levels in [('ret',np.array([.1,.5,.9])),('risk',Q)]:
                y=actual if k=='ret' else abs(actual)
                def loss(q):
                    d=y[...,None]-q;return np.maximum(d*levels,d*(levels-1)).mean(-1)
                gain=stage_day(loss(z[k+'_vol'])-loss(z[k]),m,times).mean()
                report.append(dict(snapshot=name,target=k,scored=int(m.sum()),gap_scored=int(m[gap].sum()),gain_over_recent_vol=gain,source_sha256=sha(parent/'forecasts.npz')))
    rep=pd.read_csv(Z/'results/replication.csv');assert rep.groupby('target').size().tolist()==[48,48] and not rep['practical_both'].any()
    daily=[]
    for st in ('confirmation','reserve'):
        r=splits()[st];mm=mask(p,r,st);yy=abs(p.targets[r,:,0]);vol=np.load(Z/'vol.npy',mmap_mode='r')
        old=prior_forecasts(st)['risk'];cal=np.load(W/'frozen/calibration.npz');static=np.sort((old+cal['static']*vol[r,:,None]).clip(min=0),axis=-1)
        with np.load(Z/'predictions/current-static'/f'{st}.npz') as q:delta=float(np.max(abs(q['risk'][mm]-static[mm])))
        assert delta<.001
        with np.load(Z/'predictions/stack-filtered-gru'/f'{st}.npz') as q:mix=q['risk']
        with np.load(Z/'predictions/recent-volatility'/f'{st}.npz') as q:ref=q['risk']
        for high,match in [('all',mm),('above_training_p75',mm&(vol[r]>=cal['highvol']))]:
            aq=[stage_day((yy<=mix[:,:,j]).astype(float),match,p.times[r]).mean() for j in range(3)]
            qs=[stage_day(mix[:,:,j],match,p.times[r]).mean() for j in range(3)]
            daily.append(dict(stage=st,subset=high,contracts=int(match.sum()),gain_existing=stage_day(pin(yy,old)-pin(yy,mix),match,p.times[r]).mean(),gain_recalibration=stage_day(pin(yy,static)-pin(yy,mix),match,p.times[r]).mean(),gain_recent=stage_day(pin(yy,ref)-pin(yy,mix),match,p.times[r]).mean(),daily_p50=aq[0],daily_p80=aq[1],daily_p95=aq[2],q50_bps=qs[0],q80_bps=qs[1],q95_bps=qs[2],width_bps=qs[2]-qs[0],max_recalibration_replay_error_bps=delta))
    pd.DataFrame(report).to_csv(E/'candle-repair-replay.csv',index=False);pd.DataFrame(daily).to_csv(E/'selected-size-diagnostics.csv',index=False)
if __name__=='__main__':main()

