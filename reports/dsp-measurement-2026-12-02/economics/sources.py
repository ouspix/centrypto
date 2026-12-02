"""Reconstruct frozen submissions from archived forecasts or acknowledged observer rows."""
from pathlib import Path
import json
import sqlite3

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = ROOT / ".runtime/dsp-v3"
ARCH = RUN / "continuation-20261202"
Z = RUN / "zip-extension"
PIN = ROOT / "reports/dsp-continuation-2026-12-02/evidence"
OUT = RUN / "measurement-20261202/economics"
MIN, STEP, DAY = 60_000, 300_000, 86_400_000
ARMS = ["original", "existing", "vol", "candidate", "constant", "cash", "fixed_half_reference"]


def read(path):
    return json.loads(path.read_text())


def series(m):
    return pd.to_datetime(m, unit="ms", utc=True).strftime("%Y-%m-%d")


def history():
    p = Z / "panel"
    ids = np.asarray(read(p/"panel.json")["asset_ids"])
    times = np.load(p/"times.npy", mmap_mode="r")
    active = np.load(p/"active.npy", mmap_mode="r")
    v2 = read(PIN/"risk-v2-calibration.json")
    v1 = np.load(ARCH/"frozen/calibration.npz")
    c = duckdb.connect(config={"threads": 3})
    for stage in ("discovery","confirmation","reserve"):
        ix = np.load(RUN/"five-minute-14/indices.npz")[stage]
        o, mask = times[ix]-1000, active[ix]
        forecasts = Z/"predictions"
        med = np.load(forecasts/"current"/(stage+".npz"))["ret"][:,:,1]
        sig = mask & (abs(med)>14)
        i,a = np.nonzero(sig)
        grid = pd.DataFrame(dict(origin=o[i], coin=ids[a], i=i, a=a, side=np.sign(med[i,a])))
        sql = """
          WITH minutes AS (SELECT * FROM read_parquet(?))
          SELECT g.*, CASE WHEN prior.available_at <= g.origin+1000 THEN prior.volume*prior.close*.01 END capacity,
            ent.open entry, m1.close mark1, m2.close mark2, m3.close mark3, m4.close AS exit
          FROM grid g
          LEFT JOIN minutes prior ON prior.instrument_id=g.coin AND prior.timestamp=g.origin-60000
          LEFT JOIN minutes ent ON ent.instrument_id=g.coin AND ent.timestamp=g.origin+60000
          LEFT JOIN minutes m1 ON m1.instrument_id=g.coin AND m1.timestamp=g.origin+60000
          LEFT JOIN minutes m2 ON m2.instrument_id=g.coin AND m2.timestamp=g.origin+120000
          LEFT JOIN minutes m3 ON m3.instrument_id=g.coin AND m3.timestamp=g.origin+180000
          LEFT JOIN minutes m4 ON m4.instrument_id=g.coin AND m4.timestamp=g.origin+240000
          ORDER BY g.origin,g.a
        """
        f = c.execute(sql,[str(ARCH/"execution/minutes.parquet")]).df()
        f["admit"] = (f.capacity>=100)&((f.origin+MIN)//3600000==(f.origin+STEP)//3600000)
        f["day"] = series(f.origin.to_numpy())
        f["reason"] = np.select([(f.origin+MIN)//3600000!=(f.origin+STEP)//3600000,
                                  f.capacity.isna(),f.capacity<100],
                                ["funding_boundary","unknown_capacity","capacity_rejected"],"submitted")
        day_grid = pd.DataFrame(dict(day=series(o),scheduled=len(ids),active=mask.sum(1),signals=sig.sum(1)))
        daily = day_grid.groupby("day").sum()
        daily = daily.join(f.groupby(["day","reason"]).size().unstack(fill_value=0)).fillna(0)
        for k in ("submitted","unknown_capacity","funding_boundary","capacity_rejected"):
            if k not in daily: daily[k] = 0
        daily["uncertain_intentions"] = 0
        daily["abstained"] = daily.scheduled - daily.submitted
        f = f[f.admit].copy().reset_index(drop=True)
        for name,folder in (("existing","current"),("vol","recent-volatility"),("candidate","stack-filtered-gru")):
            q = np.load(forecasts/folder/(stage+".npz"))["risk"][f.i,f.a,1]
            f[name+"_v1"] = np.where(q>=v1["cut_"+name][f.a],50.,100.)
            f[name+"_v2"] = np.where(q/np.asarray(v2["normalizers"][name])[f.a]>=v2["thresholds"][name],50.,100.)
            if name=="existing": f["base_q80"]=q
        for ver,factor in (("v1",float(v1["exposure"])),("v2",v2["factor"])):
            s=f.copy()
            for k in ("candidate","existing","vol"):
                s[k]=s[k+"_"+ver]
            s["original"],s["constant"],s["cash"],s["fixed_half_reference"]=100.,100*factor,0.,50.
            yield ver,stage,s,daily.copy(),ids
    c.close()


def snapshot(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)


def prospective(snapshot_dir,as_of):
    shadow=snapshot(snapshot_dir/"shadow.sqlite3")
    risk=snapshot(snapshot_dir/"risk-v2.sqlite3")
    plan=read(PIN/"commitment.json")
    v2_freeze=read(PIN/"risk-use-v2-registration.json")["payload"]["configuration"]["freeze_utc_ms"]
    ids=plan["instruments"]
    parent={o:(a,j) for o,a,j in shadow.execute("""
        SELECT s.origin,a.available,b.status FROM schedule s LEFT JOIN availability a USING(origin)
        LEFT JOIN batches b USING(origin) WHERE s.origin<=?""",(as_of,))}
    v2={o:(a,state) for o,a,state in risk.execute("""
        SELECT i.origin,a.available,i.state FROM intentions i
        LEFT JOIN acknowledgments a USING(origin) WHERE i.origin<=?""",(as_of,))}
    for version in ("v1","v2"):
        begin=plan["runin"] if version=="v1" else max(plan["runin"],(v2_freeze//STEP+1)*STEP)
        for phase in ("run-in","study"):
            if phase=="study":
                origins=range(plan["start"],plan["end"],STEP)
            else:
                origins=range(begin,plan["start"],STEP)
            counts={}
            intentions=[]
            dates={}
            for o in origins:
                utc_day=o//DAY
                if utc_day not in dates:
                    dates[utc_day]=series([o])[0]
                date=dates[utc_day]
                day=counts.setdefault(date,dict(scheduled=0,mature=0,future_or_immature=0,
                    active=0,signals=0,submitted=0,uncertain_intentions=0,abstained=0))
                day["scheduled"]+=len(ids)
                if o+STEP>as_of:
                    day["future_or_immature"]+=len(ids)
                    continue
                day["mature"]+=len(ids)
                available,state=parent.get(o,(None,None))
                payload={}
                if version=="v2":
                    available,state=v2.get(o,(None,None))
                deadline=plan["deadline_ms"] if version=="v1" else 58000
                if available is None or not o<=available<o+deadline or available>as_of:
                    day["uncertain_intentions"]+=len(ids)
                    continue
                if version=="v2":
                    payload=json.loads(risk.execute("SELECT payload FROM intentions WHERE origin=?",(o,)).fetchone()[0])
                forecasts={c:json.loads(p) for c,p in shadow.execute("SELECT coin,payload FROM forecasts WHERE origin=?",(o,))}
                for coin in ids:
                    fc=forecasts.get(coin,{})
                    it=fc if version=="v1" else payload.get(coin,{})
                    if not it:
                        day["uncertain_intentions"]+=1
                        continue
                    day["active"]+=int(fc.get("eligible",False))
                    day["signals"]+=int(it.get("side",0)!=0)
                    if not it.get("policy_submitted" if version=="v1" else "submit",False):
                        day["abstained"]+=1
                        continue
                    day["submitted"]+=1
                    evidence_table,label="",{}
                    due=o+STEP
                    last_receipt=min(as_of,due+plan["settlement_grace_ms"])
                    for table in ("labels","evidence"):
                        row=shadow.execute(f"SELECT payload FROM {table} WHERE origin=? AND coin=? AND received BETWEEN ? AND ? ORDER BY received DESC LIMIT 1",
                                           (o,coin,due,last_receipt)).fetchone()
                        if row:
                            evidence_table,label=table,json.loads(row[0])
                            break
                    native={x["t"]:x for x in label.get("minutes",[]) if x.get("s")==coin.split(":")[-1]}
                    def px(i,k):
                        v=native.get(o+i*MIN,{}).get(k)
                        return float(v) if v is not None else np.nan
                    d=dict(origin=o,day=date,coin=coin,side=it["side"],capacity=fc.get("capacity",np.nan),
                        base_q80=fc["existing"][1],entry=px(1,"o"),exit=px(4,"c"),
                        final_policy_label=(evidence_table=="labels" and "policy" in label),
                        fixed_half_reference=50.,**{f"mark{i}":px(i,"c") for i in (1,2,3)})
                    d.update(it["policy_amounts" if version=="v1" else "amounts"])
                    intentions.append(d)
            fields=["origin","day","coin","side","capacity","base_q80","entry","exit","mark1","mark2","mark3","final_policy_label",*ARMS]
            yield version,phase,pd.DataFrame(intentions,columns=fields).astype({k:float for k in fields if k not in ("origin","day","coin","final_policy_label")}), pd.DataFrame.from_dict(counts,orient="index").rename_axis("day"),ids
    shadow.close()
    risk.close()
