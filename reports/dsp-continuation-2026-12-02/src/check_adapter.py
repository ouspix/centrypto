"""Bounded replay on an actual previously issued adapter snapshot, isolated from the study."""
from shadow import *
import tempfile
def run():
    plan=read(E/'commitment.json') if (E/'commitment.json').exists() else dict(instruments=read(F/'protocol.json')['instruments'],features=read(Z/'panel/panel.json')['feature_names'],hashes={},bundle_digest='operational-check',clock_id='actual-snapshot-replay')
    worker=Worker(plan);r=worker.parent.execute("SELECT max(origin) FROM batches WHERE state='issued' AND origin+600000<?",(now(),)).fetchone()[0]
    forecasts,meta=worker.predict(r);assert len(forecasts)==14
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'check.sqlite3';db=connection(path)
        with db:db.executemany('INSERT INTO schedule VALUES(?,?)',[(r,'actual-replay'),(r+STEP,'failure-fixture')])
        assert persist(db,r,forecasts,meta,55000,clock=lambda:r+30000)
        db.close();db=connection(path);assert not persist(db,r,forecasts,meta,55000,clock=lambda:r+32000)
        expire(db,r+STEP+55001,55000);assert db.execute("SELECT count(*) FROM batches WHERE status='missed'").fetchone()[0]==1
        venue=NativeBars();id,item=next((k,x) for k,x in forecasts if x['eligible'])
        res=endpoint(db,venue,r,id,item);assert res and res[1]['path_valid']
        write(E/'adapter-check.json',dict(type='retrospective adapter replay with a simulated issuance clock; excluded from prospective ledger',actual_origin=r,verified_input_hashes=meta['input_hashes'],forecast_rows=len(forecasts),eligible=sum(x['eligible'] for _,x in forecasts),path_symbol=id,minute_count=len(res[1]['minutes']),restart_duplicate=False,expired_fixture_accounted=True))
if __name__=='__main__':run()

