"""Read only archived native market prints over requested closed windows."""
import json
import zlib
import pandas as pd
import psycopg
from plan import OUT, PERIOD
from trade_input import sha


def main():
    dest=OUT/"recorder"
    dest.mkdir(exist_ok=True)
    windows=pd.read_parquet(OUT/"windows.parquet").query("requestable")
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
            first={}
            for sym in sorted(windows.symbol.unique()):
                cur.execute("""select event_ms from public_market.observation where source='hl_trade'
                            and symbol=%s order by event_ms limit 1""",(sym,))
                result=cur.fetchone()
                first[sym]=result[0] if result else 2**60
            for day,g in windows[windows.origin+PERIOD>windows.symbol.map(first)].groupby("date"):
                file=dest/f"{day}.parquet"
                rows=[]
                for r in g.itertuples():
                    cur.execute(query,(r.symbol,r.origin,r.origin+PERIOD))
                    for seq,(tm,received,payload) in enumerate(cur.fetchall()):
                        p=json.loads(zlib.decompress(payload))
                        assert p["coin"]==r.symbol and int(p["time"])==tm
                        rows.append((r.origin,r.symbol,tm,received,float(p["px"]),float(p["sz"]),int(p["tid"]),seq))
                df=pd.DataFrame(rows,columns=["origin","coin","event_ms","received_ms","price","size","trade_id","seq"])
                df=df.assign(dex="hyperliquid",asset_class="perp",quote_symbol="USDC")
                df.to_parquet(file,index=False,compression="zstd")
                receipts.append(dict(date=day,requested=len(g),rows=len(df),source="ordered_shadow.public_market.observation/hl_trade",
                                     sha256=sha(file)))
    (dest/"receipts.json").write_text(json.dumps(dict(first_ms=first,days=receipts),indent=2)+"\n")
    print(sum(r["rows"] for r in receipts),"native recorder rows in",len(receipts),"UTC dates")


if __name__=="__main__":
    main()
