"""Cross-check each archived taker print against the resting counterparty and venue candle."""
import json
import duckdb
import pandas as pd
from target_windows import ROOT, OUT, HOUR, sha
from collect_native import write_tape

def main():
    for path in sorted(OUT.glob("reservoir-*.parquet")):
        r=json.loads(path.with_suffix(".json").read_text())
        out=OUT/path.name.replace("reservoir-", "matched-")
        if out.exists() and out.with_suffix(".json").exists():
            continue
        raw=ROOT/r["raw_path"]
        assert sha(raw)==r["raw_sha256"] and sha(path)==r["sha256"]
        start=r["start"]
        times=[pd.Timestamp(v,unit="ms",tz="UTC").to_pydatetime() for v in (start,start+HOUR)]
        with duckdb.connect(config={"threads":2}) as db:
            d=db.execute("""SELECT trade_id, epoch_ms(timestamp) event_ms, price::double price,
                         size::double size, crossed, side, coalesce(is_liquidation,false) liq
                         FROM read_parquet(?) WHERE dex='hyperliquid' AND asset_class='perp' AND
                         quote_symbol='USDC' AND coin=? AND timestamp>=? AND timestamp<?""",
                         [str(raw),r["symbol"],*times]).df()
        on=["trade_id","event_ms","price","size"]
        # For a liquidation either counterparty may carry the exchange flag.
        pair=d[d.crossed].merge(d[~d.crossed],on=on,how="outer",indicator=True,
                                validate="one_to_one",suffixes=("_taker","_maker"))
        assert pair._merge.eq("both").all() and pair.side_taker.ne(pair.side_maker).all()
        pair["liquidation"]=pair.liq_taker | pair.liq_maker
        tick=pd.read_parquet(path).merge(pair[on+["liquidation"]],on=on,validate="one_to_one")
        assert len(tick)==len(pair)==r["rows"]
        write_tape(out,tick,dict(source=r["source"],raw_sha256=r["raw_sha256"],symbol=r["symbol"],
                                 start=start,end=start+HOUR,matched_both_sides=True))
        print(out.name,len(tick),int(tick.liquidation.sum()),flush=True)
if __name__=="__main__":
    main()
