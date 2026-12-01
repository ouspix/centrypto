"""Descriptive run-in or fixed-endpoint evidence. Never opens a decision gate before maturity."""
from shared import *
from inference import exact_p
import pandas as pd
from risk_policy import compare
def score(db,plan,phase,at):
    limit=plan['end']+3*DAY
    scheduled=pd.read_sql_query('SELECT s.origin,b.status,b.completed,a.available FROM schedule s LEFT JOIN batches b USING(origin) LEFT JOIN availability a USING(origin) WHERE s.phase=? AND s.origin+?<=?',db,params=(phase,STEP,at))
    n=len(scheduled);ack=set(scheduled.loc[scheduled.available<scheduled.origin+plan['deadline_ms'],'origin'].astype(int))
    data=db.execute("""SELECT f.origin,f.coin,f.payload,a.available,l.received,l.payload AS label,e.received AS early_received,e.payload AS early_label
      FROM forecasts f JOIN schedule s USING(origin) JOIN availability a USING(origin) LEFT JOIN labels l USING(origin,coin)
      LEFT JOIN evidence e ON e.origin=f.origin AND e.coin=f.coin AND e.kind='partial_endpoint'
      WHERE s.phase=? AND f.origin+?<=? ORDER BY f.origin,f.coin""",(phase,STEP,at)).fetchall()
    rows=[];pol=[];ages=[];submitted=0;policy_reasons={};eligible={k:0 for k in plan['instruments']}
    for r in data:
        if r['origin'] not in ack:continue
        f=json.loads(r['payload']);coin=r['coin']
        if not f['eligible']:continue
        eligible[coin]+=1
        policy_reasons[f['policy_reason']]=policy_reasons.get(f['policy_reason'],0)+1;submitted+=int(f['policy_submitted'])
        for feat,age in zip(plan['features'],f['input_age_minutes']):ages.append((feat,age))
        if not (r['label'] or r['early_label']):continue
        y=json.loads(r['label'] or r['early_label']);t=r['origin'];item=dict(origin=t,coin=coin,high=f['high_vol'],actual=y['actual'],path=False)
        for k in ['candidate','existing','recent','recalibration']:
            q=np.array(f[k]);item[k]=pin(np.array(y['actual']),q)
            if k=='candidate':
                for i,lev in enumerate([50,80,95]):item['coverage'+str(lev)]=int(y['actual']<=q[i]);item['q'+str(lev)]=q[i]
                item['sharpness95_50']=q[2]-q[0]
        if y['path_valid']:
            truth=(y['hit']<=np.arange(1,6));item['path']=True;item['first_minute_ambiguous']=y['hit']==1
            for k in ['barrier','barrier_existing','barrier_vol']:item[k]=np.square(truth-f[k]).mean()
            gain=item['barrier_existing']-item['barrier']
            item['conservative_barrier_gain']=min(0.,gain) if y['hit']==1 else gain
        if 'policy' in y:
            for k,trade in y['policy'].items():pol.append(dict(origin=t,coin=coin,arm=k,base_q80=f["existing"][1],**trade))
        rows.append(item)
    out=dict(phase=phase,at_ms=at,mature_scheduled_origins=n,calendar_contracts=n*len(eligible),on_time=len(ack),missed_or_unacknowledged=n-len(ack),
        missed_unknown_eligibility=(n-len(ack))*len(eligible),known_ineligible=len(ack)*len(eligible)-sum(eligible.values()),eligible=eligible,scored_contracts=len(rows))
    dd=pd.DataFrame(rows);coverage={}
    for coin,num in eligible.items():
        frame=dd[dd.coin==coin] if len(dd) else dd
        coverage[coin]=dict(scheduled=n,eligible=num,size_scored=len(frame),paths=int(frame.path.sum()) if len(frame) else 0)
    out['per_coin_coverage']=coverage
    out['policy_decisions']=dict(by_reason=policy_reasons,submitted=submitted,unresolved_or_missing_execution=submitted-len(pol)//6)
    if not rows:return out
    dd['date']=dd.origin//DAY
    statistics=['candidate','existing','recent','recalibration','coverage50','coverage80','coverage95','q50','q80','q95','sharpness95_50']
    def avg(d):
        if not len(d):return None
        a=d.groupby('date')[statistics].mean().mean()
        return dict(n=len(d),days=int(d.date.nunique()),**a.to_dict(),gain_existing=a.existing-a.candidate)
    out['size']=dict(overall=avg(dd),high_volatility=avg(dd[dd.high]),per_coin={k:avg(v) for k,v in dd.groupby('coin')})
    out['source_age']={k:dict(observed=int(v.age.count()),missing=int(v.age.isna().sum()),median_minutes=None if not v.age.count() else v.age.median(),max_minutes=None if not v.age.count() else v.age.max()) for k,v in pd.DataFrame(ages,columns=['feature','age']).groupby('feature')}
    goals={'size':(dd.existing-dd.candidate).groupby(dd.date).mean()}
    path=dd[dd.path]
    if len(path):
        vals=path.groupby('date')[['barrier','barrier_existing','barrier_vol','conservative_barrier_gain']].mean().mean()
        out['barrier']=dict(n=len(path),ambiguous_first_minute=int(path.first_minute_ambiguous.sum()),**vals.to_dict())
        goals['timing']=path.groupby('date').conservative_barrier_gain.mean()
    # The dense schedule includes failures and every paired arm shares the same denominator.
    for tg,series in goals.items():
        label='size_scored' if tg=='size' else 'paths'
        valid=(phase=='study' and at>=limit and len(series)==57 and n==57*288 and len(ack)>=.95*n and all(v['eligible']>0 and v[label]>=.95*v['eligible'] and v[label]>=.9*n for v in coverage.values()) and series.std()>0)
        if not valid:out[tg+'_decision']='pending' if at<limit or phase!='study' else 'inconclusive coverage or calendar'
        else:
            rule=read(E/'inference-rule.json');stat=float(series.mean()/series.std())
            out[tg+'_inference']=dict(mean=series.mean(),statistic=stat,three_day_sign_p=exact_p(series),critical=rule['critical'])
            out[tg+'_decision']=('inconclusive validation' if not rule['validated'] else 'predictive replication within simulated class' if stat>rule['critical'] else 'loss of predictive accuracy' if stat < -rule['critical'] else 'inconclusive precision')
    if pol:
        out['risk_use']=compare(pd.DataFrame(pol))
    return out
if __name__=='__main__':
    plan=read(E/'commitment.json');db=ro(W/'shadow.sqlite3')
    out={phase:score(db,plan,phase,now()) for phase in ('run-in','study')};write(W/'status.json',out)

