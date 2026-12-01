"""Seal the dated historical addendum; keep all prospective ledger registrations open."""
from shared import *
from ops import verify,service_check
import re,subprocess,pandas as pd,sys
def main():
    plan=verify();record=E/'addendum-manifest.json'
    if record.exists():
        manifest=read(record)
        for f,h in manifest['files'].items():assert sha(ROOT/f)==h
        return print('Sealed addendum verified',sha(record))
    live=service_check()
    assert live['labels']>=1 and live['actual_eligible_forecasts']>=14 and live['study_forecasts_to_date']==0
    assert len(live['forecast_batches'])>=2 and len(live['risk_batches'])>=2
    assert all(any(line=='ActiveState=active' for line in v) for v in live['units'].values())
    assert read(E/'live-restart.json')['same_forecasts_and_intentions']
    check=(W/'independent-replay.log').read_text();assert 'reproduced six compact tables' in check
    assert 'Ran 127 tests' in (W/'upstream-tests.log').read_text() and 'Ran 12 tests' in (W/'regression-tests-full.log').read_text()
    write(E/'operating-status.json',live)
    write(E/'replay-verification.json',dict(context='independent scratch run, fresh classifier fit, quantile rescoring, regenerated economic ledger, pilot, sizing',six_tables=check.strip(),absolute_tolerance=1e-8,relative_tolerance=1e-8))
    # Bound fresh origins, confirm stored labels postdate both issue and final minute.
    db=ro(W/'shadow.sqlite3')
    assert db.execute('SELECT count(*) FROM labels l JOIN availability a USING(origin) WHERE l.received<=a.available OR l.received<l.origin+300000').fetchone()[0]==0
    for doc in DOC.glob('*.md'):
        for link in re.findall(r'\]\(([^)]+)\)',doc.read_text()):
            if '://' not in link:assert (doc.parent/link).exists(),(doc,link)
    history=ResearchLedger(H/'full-history/research-ledger.jsonl')
    pilot=read(E/'hour-pilot-registration.json')
    pilot_outputs={p.name:sha(p) for p in E.glob('pilot-*.csv')}
    pilot_sha=hashlib.sha256(json.dumps(pilot_outputs,sort_keys=True).encode()).hexdigest()
    old=[row for row in history.entries() if row['kind']=='completed_trial' and row['payload'].get('registration_hash')==pilot['hash']]
    row=old[0] if old else history.append('completed_trial',dict(registration_hash=pilot['hash'],run=str(W/'pilot'),results_sha256=pilot_sha,status='completed retrospective exploratory one-hour pilot'))
    write(E/'hour-pilot-completion.json',row)
    paths=[f for f in DOC.rglob('*') if f.is_file() and '__pycache__' not in f.parts and f!=record]
    write(record,dict(sealed_utc_ms=now(),source_commit='00a35fde1fc8388fb88be0a493d27f6407818702',open_trials=[18,19,20,22],completed_exploratory_trial=21,files={str(f.relative_to(ROOT)):sha(f) for f in sorted(paths)},source_archive_sha256=sha(Z/'manifest.json'),prospective_bundle_digest=plan['bundle_digest']))
    print('Sealed',len(paths),'files',sha(record))
if __name__=='__main__':main()

