"""Second, separately committed calibration of the same shadow sizing decision."""
from shared import *
from risk_policy import compare
from minutes import MinuteTape
from account import money,crosses_funding
import pandas as pd,argparse
ARMS=['original','existing','vol','candidate','constant','cash']
def amounts(item,a,cal):
    out={n:50. if item[k][1]/cal['normalizers'][n][a]>=cal['thresholds'][n] else 100. for n,k in [('existing','existing'),('vol','recent'),('candidate','candidate')]}
    return dict(**out,original=100.,constant=100*cal['factor'],cash=0.)
def historical():
    path=E/'risk-v2-calibration.json'
    if (E/'risk-use-v2-registration.json').exists():raise RuntimeError('Already registered')
    p=Panel.load(Z/'panel');ss=splits();tape=MinuteTape(p);results={}
    for st in ('discovery','confirmation','reserve'):
        r=ss[st];cur=prior_forecasts(st);t=p.times[r]-1000;ti,a=np.nonzero(p.active[r]&(abs(cur['ret'][:,:,1])>14));o=t[ti];v=tape.ix(o-MIN)
        admit=(tape.available_at[v,a]<=o+1000)&(.01*tape.close[v,a]*tape.volume[v,a]>=100)&~crosses_funding(o+MIN,o+STEP)
        qs={}
        for n,folder in [('existing','current'),('vol','recent-volatility'),('candidate','stack-filtered-gru')]:
            with np.load(Z/'predictions'/folder/f'{st}.npz') as z:qs[n]=z['risk'][:,:,1]
        if st=='discovery':
            normal={k:[float(np.median(q[p.active[r,i],i])) for i in range(len(p.asset_ids))] for k,q in qs.items()}
            thresholds={k:float(np.quantile((q[ti,a]/np.array(normal[k])[a])[admit],.75)) for k,q in qs.items()}
            reduced=qs['candidate'][ti,a]/np.array(normal['candidate'])[a]>=thresholds['candidate']
            cal=dict(normalizers=normal,thresholds=thresholds,factor=float(np.where(reduced,.5,1.)[admit].mean()),development_submissions=int(admit.sum()),development_reductions=int((admit&reduced).sum()))
            write(path,cal)
        qty={k:np.where(q[ti,a]/np.array(cal['normalizers'][k])[a]>=cal['thresholds'][k],50.,100.) for k,q in qs.items()}
        qty.update(original=np.full(len(o),100.),constant=np.full(len(o),100*cal['factor']),cash=np.zeros(len(o)))
        side=np.sign(cur['ret'][ti,a,1]);px=tape.open[tape.ix(o+MIN),a];end=tape.close[tape.ix(o+4*MIN),a]
        ok=admit&np.isfinite(px+end);records=[]
        for k,q in qty.items():
            n,g,fee,slip,net=money(side[ok],px[ok],end[ok],q[ok],14)
            records.append(pd.DataFrame(dict(arm=k,origin=o[ok],notional=q[ok],net=net,turnover=n*(px[ok]+end[ok]),base_q80=qs['existing'][ti,a][ok])))
        results[st]=dict(submitted=int(admit.sum()),scored=int(ok.sum()),candidate_reduced=int((ok&(qty['candidate']==50)).sum()),arms=compare(pd.concat(records)))
    write(E/'risk-v2-historical.json',results)
def freeze():
    plan=read(E/'commitment.json')
    spec=dict(takes_effect=plan['start'],end=plan['end'],reason='v1 applied the half-cap on every scored May submission. Same use, v2 cut calibrated on May admitted directional opportunities. Later periods already exposed, no fresh outcomes reviewed.',
              arms=ARMS,rule='q80 divided by per-coin May active median; global 75th percentile of this ratio over May submissions, independently for each forecast arm. Halve above or at threshold. Other methods, cap, direction, exit, funding, risk budget, matched-exposure and turnover accounting inherited from v1.',
              primary='Economic descriptive only, no promotion or alpha. Compare candidate vs constant and vs recent-volatility and existing at equivalent entry exposure. Report realized downside, drawdown, turnover and pending exits. v1 stays separately recorded.',
              cal_hash=sha(E/'risk-v2-calibration.json'),software_sha=sha(Path(__file__)),parent_sha=sha(E/'commitment.json'),freeze_utc_ms=now())
    assert spec['freeze_utc_ms']<spec['takes_effect']
    register('risk-use-v2',spec)
def local_db():
    db=sqlite3.connect(W/'risk-v2.sqlite3',timeout=5);db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA synchronous=FULL')
    db.executescript('CREATE TABLE IF NOT EXISTS schedule(origin INTEGER PRIMARY KEY,phase TEXT);CREATE TABLE IF NOT EXISTS intentions(origin INTEGER PRIMARY KEY,issued INTEGER,state TEXT,payload TEXT);CREATE TABLE IF NOT EXISTS acknowledgments(origin INTEGER PRIMARY KEY,available INTEGER);')
    for t in ('schedule','intentions','acknowledgments'):
        for op in ('UPDATE','DELETE'):db.execute(f"CREATE TRIGGER IF NOT EXISTS imm_{t}_{op} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT,'append only'); END")
    return db
def watch():
    spec=read(E/'risk-use-v2-registration.json')['payload']['configuration'];cal=read(E/'risk-v2-calibration.json');plan=read(E/'commitment.json')
    assert sha(Path(__file__))==spec['software_sha'] and sha(E/'risk-v2-calibration.json')==spec['cal_hash'] and sha(E/'commitment.json')==spec['parent_sha']
    db=local_db();parent=ro(W/'shadow.sqlite3');begin=max(plan['runin'],(spec['freeze_utc_ms']//STEP+1)*STEP)
    with db:db.executemany('INSERT OR IGNORE INTO schedule VALUES(?,?)',[(o,'study' if o>=plan['start'] else 'run-in') for o in range(begin,plan['end'],STEP)])
    while now()<plan['end']+MIN:
        at=now();o=at//STEP*STEP
        with db:db.execute("INSERT OR IGNORE INTO intentions SELECT origin,?,'missed','{}' FROM schedule WHERE origin+58000<=? AND origin NOT IN(SELECT origin FROM intentions)",(at,at))
        if begin<=o<plan['end'] and 0<at-o<58000 and not db.execute('SELECT 1 FROM intentions WHERE origin=?',(o,)).fetchone():
            ack=parent.execute('SELECT available FROM availability WHERE origin=?',(o,)).fetchone()
            if ack and ack[0]<o+plan['deadline_ms']:
                group={}
                for row in parent.execute('SELECT coin,payload FROM forecasts WHERE origin=?',(o,)):
                    item=json.loads(row['payload']);a=plan['instruments'].index(row['coin'])
                    group[row['coin']]=dict(submit=item.get('policy_submitted',False),reason=item.get('policy_reason',item['reason']),side=item.get('side',0),amounts=amounts(item,a,cal) if item['eligible'] else {},base_q80=item['existing'][1] if item['eligible'] else None)
                assert len(group)==len(plan['instruments'])
                if now()<o+58000:
                    with db:db.execute('INSERT INTO intentions VALUES(?,?,?,?)',(o,now(),'issued',json.dumps(group,allow_nan=False)))
                    with db:db.execute('INSERT INTO acknowledgments VALUES(?,?)',(o,now()))
        time.sleep(.5)
def status():
    plan=read(E/'commitment.json');db=ro(W/'risk-v2.sqlite3');parent=ro(W/'shadow.sqlite3');result={}
    for phase in ('study','run-in'):
        rows=db.execute('SELECT s.origin,i.state,i.payload,a.available FROM schedule s LEFT JOIN intentions i USING(origin) LEFT JOIN acknowledgments a USING(origin) WHERE s.phase=? AND s.origin+?<=?',(phase,STEP,now())).fetchall()
        submitted=0;ok_batches=0;records=[];unresolved=0
        for row in rows:
            o=row['origin']
            if row['available'] is None or row['available']>=o+58000:continue
            ok_batches+=1
            for coin,it in json.loads(row['payload']).items():
                if not it['submit']:continue
                submitted+=1;l=parent.execute('SELECT payload FROM labels WHERE origin=? AND coin=?',(o,coin)).fetchone()
                if not l or 'policy' not in json.loads(l[0]):unresolved+=1;continue
                leg=json.loads(l[0])['policy']['original'];px=leg['entry'];end=leg['exit']
                for k,v in it['amounts'].items():
                    qty,g,fee,slip,net=money(it['side'],px,end,v,14)
                    records.append(dict(arm=k,origin=o,notional=v,net=net,turnover=qty*(px+end),base_q80=it['base_q80']))
        result[phase]=dict(mature_batches=len(rows),on_time=ok_batches,submitted=submitted,unresolved=unresolved,arms=compare(pd.DataFrame(records)))
    write(W/'risk-v2-status.json',result)
if __name__=='__main__':
    import sys
    {'develop':historical,'freeze':freeze,'watch':watch,'status':status}[sys.argv[1]]()

