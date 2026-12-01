"""Isolated observer. Reads the older collector's feed, writes only its own audit ledger."""
from shared import *
from components import features,load_net,recurrent,hit_controls
from account import money,crosses_funding,exits
from centrypto_research.data import build_panel
import argparse,joblib,pandas as pd,torch,math
from concurrent.futures import ThreadPoolExecutor
from download_crypto_roster import PublicInfo
def j(v):return json.dumps(v,separators=(',',':'),allow_nan=False,default=lambda x:x.item())
def connection(path):
    db=sqlite3.connect(path,timeout=10);db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA synchronous=FULL')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS schedule(origin INTEGER PRIMARY KEY,phase TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS batches(origin INTEGER PRIMARY KEY,status TEXT NOT NULL,completed INTEGER NOT NULL,meta TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS forecasts(origin INTEGER,coin TEXT,payload TEXT NOT NULL,PRIMARY KEY(origin,coin));
    CREATE TABLE IF NOT EXISTS availability(origin INTEGER PRIMARY KEY,available INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS labels(origin INTEGER,coin TEXT,received INTEGER,payload TEXT NOT NULL,PRIMARY KEY(origin,coin));
    CREATE TABLE IF NOT EXISTS attempts(origin INTEGER,at INTEGER,operation TEXT,detail TEXT,UNIQUE(origin,at,operation));
    CREATE TABLE IF NOT EXISTS retries(origin INTEGER,coin TEXT,at INTEGER,PRIMARY KEY(origin,coin,at));
    CREATE TABLE IF NOT EXISTS evidence(origin INTEGER,coin TEXT,kind TEXT,received INTEGER,payload TEXT NOT NULL,PRIMARY KEY(origin,coin,kind));""")
    for table in ('schedule','batches','forecasts','availability','labels','attempts','evidence','retries'):
        for op in ('UPDATE','DELETE'):
            db.execute(f"CREATE TRIGGER IF NOT EXISTS lock_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'append only'); END")
    return db
def expire(db,at,deadline):
    with db:db.execute("INSERT OR IGNORE INTO batches SELECT origin,'missed',?,'{}' FROM schedule WHERE origin+?<=? AND origin NOT IN (SELECT origin FROM batches)",(at,deadline,at))
def minute_cache(symbol):
    f=F/'live/candles'/(symbol+'.json')
    return read(f) if f.is_file() else {}
def persist(db,origin,payload,meta,deadline,clock=now):
    if clock()>=origin+deadline:return False
    with db:
        if db.execute('SELECT 1 FROM batches WHERE origin=?',(origin,)).fetchone():return False
        completed=clock()
        db.execute('INSERT INTO batches VALUES(?,?,?,?)',(origin,'computed',completed,j(meta)))
        db.executemany('INSERT INTO forecasts VALUES(?,?,?)',[(origin,coin,j(item)) for coin,item in payload])
        if clock()>=origin+deadline:raise TimeoutError('inference missed deadline before commit')
    # A crash between transactions leaves a visible, unacknowledged, unscorable batch.
    at=clock()
    with db:db.execute('INSERT INTO availability VALUES(?,?)',(origin,at))
    return at<origin+deadline
class Worker:
    def __init__(self,plan):
        self.plan=plan;self.cfg=read(F/'frozen/five-minute-14/config.json')['data']
        self.parent=ro(F/'ledger.sqlite3');self.ids=plan['instruments']
        torch.set_num_threads(2);torch.set_float32_matmul_precision('high')
        self.net=load_net();self.cal=dict(np.load(W/'frozen/calibration.npz'));self.stats=dict(np.load(W/'frozen/preprocessing.npz'))
        self.tree=joblib.load(W/'frozen/barrier.joblib')
        for f,h in plan['hashes'].items():
            if sha(ROOT/f)!=h:raise RuntimeError('Frozen component mismatch '+f)
    def predict(self,o):
        row=self.parent.execute("SELECT * FROM batches WHERE origin=? AND state='issued'",(o,)).fetchone()
        if row is None:return
        folder=F/'live'/str(o);hashes=json.loads(row['input_hashes'])
        if any(sha(folder/f)!=h for f,h in hashes.items()):raise ValueError('Parent snapshot hash mismatch')
        p=build_panel(folder,self.cfg)
        if p.times[-1]!=o+1000 or list(p.asset_ids)!=self.ids or list(p.feature_names)!=self.plan['features'] or len(p.times)<288:raise ValueError('Panel schema, history or clock')
        views,vol,tab=features(p,self.stats);i=len(p.times)-1
        g=recurrent(self.net,views,p.active,i)*vol[i,:,None]
        rows={r['coin']:dict(r) for r in self.parent.execute('SELECT * FROM predictions WHERE origin=?',(o,))}
        if set(rows)!=set(self.ids):raise ValueError('Incomplete upstream ledger')
        cdf=self.tree.predict_proba(tab[i].astype('float32')).cumsum(1)[:,:5]
        out=[]
        for a,id in enumerate(self.ids):
            r=rows[id];ok=bool(r['eligible']) and bool(p.active[i,a]);v=float(vol[i,a])
            item=dict(eligible=ok,reason='issued' if ok else 'missing_current_complete_bar',input_mask=p.observed[i,a].astype(int).tolist(),
                input_age_minutes=[float(x) if h else None for x,h in zip(p.ages[i,a],p.observed[i,a])])
            if ok:
                if not np.isclose(v,r['scale'],atol=.0002):raise ValueError('Scale mismatch')
                base=np.array([r[k] for k in ('m50','m80','m95')]);vr=np.array([r[k] for k in ('bm50','bm80','bm95')]);mix=.75*base+.25*g[a]
                static=np.sort((base+v*self.cal['static'][a]).clip(min=0))
                controls=hit_controls(np.array([v]),np.array([base[0]]),self.cal)
                cashcap=None;cache=minute_cache(id.split(':')[-1])
                if cache.get('cutoff')==o:
                    bar=next((x for x in reversed(cache['rows']) if x['t']==o-MIN),None)
                    if bar:cashcap=.01*float(bar['v'])*float(bar['c'])
                side=int(np.sign(r['r50'])) if abs(r['r50'])>14 else 0
                can=bool(side and not crosses_funding(o+MIN,o+STEP) and cashcap is not None and cashcap>=100)
                amounts={n:(50. if q[1]>=self.cal['cut_'+n][a] else 100.) for n,q in [('existing',base),('vol',vr),('candidate',mix)]}
                amounts.update(original=100.,constant=100*float(self.cal['exposure']),cash=0.)
                item.update(close=r['last_close'],scale=v,high_vol=bool(v>=self.cal['highvol'][a]),existing=base.tolist(),recent=vr.tolist(),candidate=mix.tolist(),
                    recalibration=static.tolist(),barrier=cdf[a].tolist(),barrier_existing=controls[1][0].tolist(),barrier_vol=controls[0][0].tolist(),
                    side=side,capacity=cashcap,policy_submitted=can,policy_amounts=amounts,policy_reason='submitted' if can else ('no_directional_signal' if not side else 'scheduled_funding_boundary' if crosses_funding(o+MIN,o+STEP) else 'missing_prior_minute' if cashcap is None else 'predecision_participation_cap'))
            out.append((id,item))
        return out,dict(parent_issue=row['seen_ms'],input_hashes=hashes,freeze=self.plan['bundle_digest'],source_clock=self.plan['clock_id'],cutoff=o+1000)
def valid_native(row,sym,step):
    return row['s']==sym and row['i']==('1m' if step==MIN else '5m') and int(row['T'])+1==int(row['t'])+step and int(row['t'])%step==0 and all(np.isfinite(float(row[k])) and float(row[k])>0 for k in 'ohlc') and float(row['v'])>=0
def endpoint(db,worker,o,id,item):
    sym=id.split(':')[-1];cache=minute_cache(sym);wanted=set(o+j*MIN for j in range(5))
    raw=[x for x in cache.get('rows',[]) if x['t'] in wanted] if cache.get('cutoff',0)>=o+STEP else []
    if len(raw)<5:
        raw=[x for x in PublicInfo().call(dict(type='candleSnapshot',req=dict(coin=sym,interval='1m',startTime=o,endTime=o+STEP-1)),50) if x['t'] in wanted]
    raw.sort(key=lambda x:x['t'])
    if len({x['t'] for x in raw})!=len(raw) or any(not valid_native(x,sym,MIN) for x in raw):raise ValueError('Invalid native path')
    if not raw or raw[-1]['t']!=o+STEP-MIN:return None
    received=now();end=float(raw[-1]['c']);label=dict(actual=abs(10000*np.log(end/item['close'])),close=end,source='Hyperliquid native 1m',minutes=raw,path_valid=False)
    if len(raw)==5:
        five=worker.native_five(o,sym)
        if five:
            agg=[float(raw[0]['o']),max(float(x['h']) for x in raw),min(float(x['l']) for x in raw),end,sum(float(x['v']) for x in raw)]
            native=[float(five[k]) for k in 'ohlcv'];match=np.array_equal(agg[:4],native[:4]) and np.isclose(agg[4],native[4],rtol=1e-6,atol=1e-8)
            label.update(five=five,path_valid=bool(match))
            if match:
                touched=[max(np.log(float(x['h'])/item['close']),np.log(item['close']/float(x['l'])))*1e4>=item['scale'] for x in raw]
                label['hit']=touched.index(True)+1 if any(touched) else 6
        if item['policy_submitted']:
            px=float(raw[1]['o']);label['policy_entry_ms']=o+MIN;label['policy_exit_ms']=o+STEP
            label['policy']={k:dict(entry=px,exit=end,quantity=v/px,side=item['side'],notional=v,net=float(money(item['side'],px,end,v,14)[-1]),turnover=v*(1+end/px)) for k,v in item['policy_amounts'].items()}
    return now(),label
class NativeBars:
    def __init__(self):self.fives={}
    def native_five(self,o,sym):
        if (o,sym) not in self.fives:
            # One request per coin, shared across outstanding origins, retaining native endpoint provenance.
            end=min(now()//STEP*STEP,o+3*DAY)
            data=PublicInfo().call(dict(type='candleSnapshot',req=dict(coin=sym,interval='5m',startTime=o,endTime=end-1)),50)
            for x in data:
                if valid_native(x,sym,STEP) and x['t']<end:self.fives[x['t'],sym]=x
        return self.fives.get((o,sym))
def settle(db,venue,at,deadline):
    todo=db.execute("""SELECT f.origin,f.coin,f.payload FROM forecasts f JOIN availability a USING(origin) LEFT JOIN labels l USING(origin,coin)
        WHERE l.coin IS NULL AND a.available<f.origin+? AND f.origin+300000<=? AND f.origin+300000+259200000>=?
        AND json_extract(f.payload,'$.eligible')=1 ORDER BY coalesce((SELECT max(at) FROM retries h WHERE h.origin=f.origin AND h.coin=f.coin),0),f.origin LIMIT 140""",(deadline,at,at)).fetchall()
    def fetch(row):
        o,id,data=row
        try:return o,id,endpoint(db,venue,o,id,json.loads(data)),None
        except Exception as e:return o,id,None,str(e)[:350]
    with ThreadPoolExecutor(4) as pool:
        for o,id,res,err in pool.map(fetch,todo):
            with db:db.execute('INSERT OR IGNORE INTO retries VALUES(?,?,?)',(o,id,now()))
            if err:
                with db:db.execute('INSERT OR IGNORE INTO attempts VALUES(?,?,?,?)',(o,now(),'settle',id+' '+err))
            if not res:continue
            ts,label=res
            if ts>o+STEP+3*DAY:continue
            # Keep partial endpoints separately and retry path collection during the entire grace period.
            if not label['path_valid']:
                with db:db.execute('INSERT OR IGNORE INTO evidence VALUES(?,?,?,?,?)',(o,id,'partial_endpoint',ts,j(label)))
                continue
            with db:db.execute('INSERT OR IGNORE INTO labels VALUES(?,?,?,?)',(o,id,ts,j(label)))
def run():
    plan=read(E/'commitment.json');db=connection(W/'shadow.sqlite3');d=plan['deadline_ms'];worker=Worker(plan);venue=NativeBars()
    with db:db.executemany('INSERT OR IGNORE INTO schedule VALUES(?,?)',[(o,'study' if o>=plan['start'] else 'run-in') for o in range(plan['runin'],plan['end'],STEP)])
    lastsettle=0
    while now()<plan['end']+3*DAY+STEP:
        at=now();o=at//STEP*STEP;expire(db,at,d)
        if plan['runin']<=o<plan['end'] and 1000<=at-o<d and not db.execute('SELECT 1 FROM batches WHERE origin=?',(o,)).fetchone():
            try:
                result=worker.predict(o)
                if result:persist(db,o,*result,d)
            except Exception as e:
                with db:db.execute('INSERT OR IGNORE INTO attempts VALUES(?,?,?,?)',(o,now(),'issue',str(e)[:400]))
                time.sleep(2)
        elif at-lastsettle>20000 and (at-o>d or o>=plan['end']) and at-o<STEP-30000:
            settle(db,venue,at,d);lastsettle=now()
        time.sleep(1)
    expire(db,now(),d)
if __name__=='__main__':run()

