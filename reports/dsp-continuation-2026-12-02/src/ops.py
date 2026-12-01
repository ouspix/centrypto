"""Verify the independently registered bundle and materialize status/fixed-endpoint reports."""
from shared import *
import subprocess,sys
def verify():
    plan=read(E/'commitment.json');ledger=ResearchLedger(H/'full-history/research-ledger.jsonl').entries()
    for k in ('size','timing','risk-use','risk-use-v2'):
        entry=read(E/(k+'-registration.json'))
        assert any(row==entry for row in ledger)
        c=entry['payload']['configuration']
        if k=='risk-use-v2':
            assert c['parent_sha']==sha(E/'commitment.json') and c['software_sha']==sha(DOC/'src/risk_v2.py') and c['cal_hash']==sha(E/'risk-v2-calibration.json')
            continue
        assert c['question']==plan['questions'][k] and all(c[key]==v for key,v in plan.items() if key not in ('sealed_ms','questions'))
    assert plan['sealed_ms']<plan['runin']<plan['start']<plan['end']
    assert all(sha(ROOT/f)==h for f,h in plan['hashes'].items())
    assert plan['feature_schema_sha256']==hashlib.sha256(json.dumps(plan['features']).encode()).hexdigest()
    return plan
def monitor():
    from evaluate import score
    from risk_v2 import status
    plan=verify();db=ro(W/'shadow.sqlite3');status()
    at=now();doc={phase:score(db,plan,phase,at) for phase in ('run-in','study')};write(W/'status.json',doc)
    if at>=plan['end']+3*DAY+STEP and not (W/'FINAL.json').exists():
        obj=dict(asof_ms=at,commitment=sha(E/'commitment.json'),forecast=doc['study'],economic=read(W/'risk-v2-status.json')['study'])
        with (W/'FINAL.json').open('x') as out:json.dump(obj,out,allow_nan=False,indent=2)
def service_check():
    db=ro(W/'shadow.sqlite3');extra=ro(W/'risk-v2.sqlite3');plan=read(E/'commitment.json')
    result=dict(asof_ms=now(),units={},commitment=sha(E/'commitment.json'),original_protocol=sha(F/'protocol.json'))
    for unit in ('centrypto-dsp-continuation','centrypto-dsp-risk-v2','centrypto-dsp-forward-feed'):
        result['units'][unit]=subprocess.check_output(['systemctl','--user','show',unit+'.service','-p','ActiveState','-p','MainPID','-p','NRestarts'],text=True).splitlines()
    result['forecast_batches']=[dict(r) for r in db.execute('SELECT b.origin,b.status,b.completed,a.available,count(f.coin) contracts FROM batches b LEFT JOIN availability a USING(origin) LEFT JOIN forecasts f USING(origin) GROUP BY b.origin ORDER BY b.origin DESC LIMIT 10')]
    result['labels']=db.execute('SELECT count(*) FROM labels').fetchone()[0]
    result['size_endpoints_pending_path']=db.execute('SELECT count(*) FROM evidence e LEFT JOIN labels l USING(origin,coin) WHERE l.coin IS NULL').fetchone()[0]
    result['actual_eligible_forecasts']=db.execute("SELECT count(*) FROM forecasts WHERE json_extract(payload,'$.eligible')=1").fetchone()[0]
    result['risk_batches']=[dict(r) for r in extra.execute('SELECT i.origin,i.state,i.issued,a.available FROM intentions i LEFT JOIN acknowledgments a USING(origin) ORDER BY i.origin DESC LIMIT 10')]
    result['scheduled_origins']=db.execute("SELECT count(*) FROM schedule WHERE phase='study'").fetchone()[0]
    result['study_forecasts_to_date']=db.execute("SELECT count(*) FROM forecasts JOIN schedule USING(origin) WHERE phase='study'").fetchone()[0]
    result['issue_errors']=[dict(r) for r in db.execute("SELECT * FROM attempts WHERE operation='issue' ORDER BY at DESC LIMIT 6")]
    return result
if __name__=='__main__':
    if sys.argv[1]=='verify':verify()
    elif sys.argv[1]=='status':monitor()
    else:print(json.dumps(service_check(),indent=2))

