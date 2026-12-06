"""Recover every eligible competitor's native path on the sealed transfer clocks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import zlib

import numpy as np
import pandas as pd

from inputs import HERE, OUT, CORRECTION, CLOCK, KEY, PERIOD, MIN, audit, corrected, digest, one, revised_catalog
from dataset import key_of
import adjudicate as validation
from exact_replay import CANDLES, native_values, official_values, validate
import trade_input
import portal
import tardis_sample

SOURCE = OUT/"transfer-source"


def lock():
    names=["thresholds.csv","calibration.json","transfer-keys.parquet","transfer-calls.parquet"]
    path=OUT/"transfer-seal.json"
    values={n:digest(OUT/n) for n in names}
    if path.exists():
        assert json.loads(path.read_text())==values,"April thresholds or locked transfer keys changed"
    else:
        path.write_text(json.dumps(values,indent=2)+"\n")


def prepare():
    lock()
    SOURCE.mkdir(exist_ok=True)
    ref = corrected()
    f = pd.read_parquet(OUT/"transfer-keys.parquet")
    panel,*_ = one.panel_and_labels()
    f = pd.concat([p.join(audit(p,ref[ref.stage.eq(stage)],panel,stage)) for stage,p in f.groupby("stage")]).sort_index()
    f.to_parquet(OUT/"transfer-graded-eligibility.parquet",index=False)
    catalog = ref.set_index(key_of(ref.origin,ref.asset),verify_integrity=True)
    entries = []
    for bucket in (0,1,-1):
        parent = f.origin.to_numpy()//PERIOD*PERIOD + bucket*PERIOD
        key = key_of(parent,f.asset)
        current = catalog.reindex(key).reset_index(drop=True)
        if bucket>=0:
            scope = f[f"bucket{bucket}"].to_numpy()
            use = scope>=3
        else:
            scope = np.full(len(f),-1)
            use = (f.bucket0.to_numpy()>=3) & current.stage.eq(f.stage.to_numpy()).to_numpy()
        entries.append(pd.DataFrame(dict(warning=f.origin,origin=parent,asset=f.asset,stage=f.stage,
                                          scope=scope,reference=bucket))[use])
    k = pd.concat(entries,ignore_index=True)
    k.to_parquet(OUT/"transfer-path-keys.parquet",index=False)
    w = k.drop_duplicates(KEY)[KEY].merge(ref,on=KEY,how="left",validate="one_to_one")
    names = json.loads((OUT.parent/"zip-extension/panel/panel.json").read_text())["asset_ids"]
    w["symbol"] = [names[a].split(":")[-1] for a in w.asset]
    w["date"] = pd.to_datetime(w.origin,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    # Native clear and exact windows already decide the path. Query every other relevant usable reference.
    w["requestable"] = w.anchor_price.gt(0) & w.band_bp.gt(0) & ~w.conflict.eq(True)
    w["needs_trades"] = w.requestable & ~w.status.eq("clear") & ~w.exact_cross.eq(True)
    w.to_parquet(SOURCE/"plan.parquet",index=False)
    print(f"Native transfer plan has {len(w):,} contract windows, {w.needs_trades.sum():,} need fills.",flush=True)


def recorder(w):
    import psycopg
    dest = SOURCE/"recorder"
    dest.mkdir(exist_ok=True)
    if (dest/"receipts.json").exists():
        return
    passfile=OUT.parent/"db/pgpass"
    host,port,db,user,_=next(line.split(":",4) for line in passfile.read_text().splitlines()
                             if line.split(":",4)[2]=="ordered_shadow")
    query="""select event_ms,received_ms,payload from public_market.observation
             where source='hl_trade' and symbol=%s and event_ms >= %s and event_ms < %s
             order by event_ms,received_ms,fingerprint"""
    receipts=[]
    with psycopg.connect(host=host,port=port,dbname=db,user=user,passfile=str(passfile),connect_timeout=8,
            options="-c default_transaction_read_only=on -c statement_timeout=25000") as conn:
        with conn.cursor() as cur:
            cur.execute("set transaction isolation level repeatable read read only")
            for day,g in w[w.date.ge("2026-11-22")].groupby("date"):
                file=dest/f"{day}.parquet"
                rows=[]
                for r in g.itertuples():
                    cur.execute(query,(r.symbol,r.origin,r.origin+PERIOD))
                    for seq,(tm,received,payload) in enumerate(cur.fetchall()):
                        p=json.loads(zlib.decompress(payload))
                        assert p["coin"]==r.symbol and int(p["time"])==tm
                        rows.append((r.origin,r.symbol,tm,received,float(p["px"]),float(p["sz"]),int(p["tid"]),seq))
                df=pd.DataFrame(rows,columns=["origin","coin","event_ms","received_ms","price","size","trade_id","seq"])
                df.assign(dex="hyperliquid",asset_class="perp",quote_symbol="USDC").to_parquet(file,index=False)
                receipts.append(dict(date=day,requested=len(g),rows=len(df),source="ordered_shadow.public_market.observation/hl_trade",
                                     sha256=digest(file)))
    (dest/"receipts.json").write_text(json.dumps(dict(days=receipts),indent=2)+"\n")


def tardis_fetch(job):
    symbol, keys = job
    if symbol != "kPEPE":
        return tardis_sample.fetch(job)
    # Tardis publishes the Hyperliquid kPEPE market under its uppercase data symbol.
    r = tardis_sample.fetch(("KPEPE",keys))
    if r["status"]=="fetched":
        raw = SOURCE/"tardis/KPEPE.parquet"
        file = SOURCE/"tardis/kPEPE.parquet"
        x = pd.read_parquet(raw)
        assert x.coin.eq("KPEPE").all()
        x.assign(coin=symbol).to_parquet(file,index=False,compression="zstd")
        r.update(symbol=symbol, source_symbol="KPEPE", selected_sha256=digest(file))
    return r

def fetch(kind):
    w = pd.read_parquet(SOURCE/"plan.parquet").query("needs_trades")
    if kind=="reservoir":
        trade_input.CACHE = SOURCE/"trade-days"
        trade_input.CACHE.mkdir(exist_ok=True)
        catalog = {r["path"][-18:-8]:r for r in json.loads((CLOCK/"source-catalog.json").read_text())}
        jobs = [(d,g,catalog[d]) for d,g in w.groupby("date") if d in catalog]
        fn = lambda job: trade_input.fetch_day(*job)
        workers = 5
    elif kind=="sqd":
        portal.CACHE = SOURCE/"portal"
        portal.CACHE.mkdir(exist_ok=True)
        # Fill the dates before the historical recorder starts first. Limit one pass per window.
        jobs = list(w[w.date.gt("2026-11-17") & w.date.lt("2026-12-01")].groupby("origin"))
        fn,workers = portal.fetch,3
    elif kind=="recorder":
        recorder(w)
        return
    else:
        tardis_sample.DEST = SOURCE/"tardis"
        tardis_sample.DEST.mkdir(exist_ok=True)
        jobs = [(s,set(g.origin)) for s,g in w[w.date.eq("2026-12-01")].groupby("symbol")]
        fn,workers = tardis_fetch,3
    print(kind,len(jobs),"requests",flush=True)
    receipts=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,r in enumerate(pool.map(fn,jobs),1):
            receipts.append(r)
            print(i, r.get("day",r.get("origin",r.get("symbol"))),r["status"],r.get("rows",0),flush=True)
    if kind=="tardis":
        (tardis_sample.DEST/"receipts.json").write_text(json.dumps(receipts,indent=2)+"\n")


def reconcile(era):
    w = pd.read_parquet(SOURCE/"plan.parquet")
    early = w.date.le("2026-11-17")
    w = w[early if era=="early" else ~early]
    need = w[w.needs_trades]
    candles = native_values(need)
    official = official_values()
    agg = validation.aggregates(need)
    validation.OUT = SOURCE
    rows=[]
    for day,part in need.groupby("date"):
        sources=validation.load_day(day,part)
        for r in part.itertuples():
            key=(r.origin,r.symbol)
            native = candles[r.origin,r.asset]
            candidates=sources.get(key,[])
            row=validation.adjudicate(r,candidates,native,official.get(key),agg.get(key))
            if not row["accepted"] and row["method"]!="conflicting_validated_native_trades" and int(r.first_hit_mask) in (1,2,4,8,16):
                offset = int(r.first_hit_mask).bit_length()-1
                lo = r.origin+offset*MIN
                single = [(s,d,t[t.event_ms.between(lo,lo+MIN-1)],False,offset)
                          for s,d,t,_,k in candidates if k is None]
                if single:
                    alternative = validation.adjudicate(r,single,native,official.get(key),agg.get(key))
                    if alternative["accepted"]:
                        row=alternative
            rows.append(row)
    ledger = pd.DataFrame(rows)
    ledger.to_parquet(OUT/f"transfer-recovery-{era}.parquet",index=False)
    print(era,len(ledger),"queried contract windows;",int(ledger.accepted.sum()),"admitted",flush=True)


def combine():
    w=pd.read_parquet(SOURCE/"plan.parquet")
    ledger=pd.concat([pd.read_parquet(OUT/f"transfer-recovery-{era}.parquet") for era in ("early","late")],ignore_index=True)
    file=OUT/"transfer-recovery-hourly.parquet"
    if file.exists():
        hour=pd.read_parquet(file)
        if len(hour):
            u=pd.MultiIndex.from_frame(hour[KEY])
            mask=pd.MultiIndex.from_frame(ledger[KEY]).isin(u)
            assert not ledger.loc[mask,"accepted"].any() and mask.sum()==len(hour)
            ledger=pd.concat([ledger[~mask],hour],ignore_index=True)
    assert len(ledger)==w.needs_trades.sum()
    ledger.to_parquet(OUT/"transfer-recovery.parquet",index=False)
    w = w.merge(ledger[KEY+["accepted","method","source","exact_ms"]],on=KEY,how="left",validate="one_to_one")
    w["evidence"] = np.select(
        [w.status.isna(),w.conflict.eq(True),w.exact_cross.eq(True),w.status.eq("clear"),w.accepted.eq(True),w.needs_trades],
        ["no_catalog_reference","conflict","archived_exact","archived_clear","admitted_trades","trade_time_unverified"],
        default="anchor_unavailable")
    w.to_parquet(OUT/"transfer-window-evidence.parquet",index=False)
    w.groupby(["evidence","status"],dropna=False).size().rename("contract_windows").to_csv(OUT/"transfer-coverage.csv")
    print(w.evidence.value_counts().to_string(),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("step",choices=["prepare","reservoir","sqd","recorder","tardis","early","late","combine"])
    step=p.parse_args().step
    if step=="prepare":
        prepare()
    elif step in ("early","late"):
        reconcile(step)
    elif step=="combine":
        combine()
    else:
        fetch(step)
