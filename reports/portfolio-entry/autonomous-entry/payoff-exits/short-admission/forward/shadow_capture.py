"""Record receipt-timed public inputs for the short gate shadow study."""
import argparse
import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
sys.path[:0] = [str(ROOT/"reports/capped-entry-value"),str(ROOT/"reports/gdelt-news-backfill")]
from public_archive import Archive, fetch, now
from ingest import BASE, eligible
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

CACHE = ROOT/"data/research/centrypto/ordered-short-shadow"
DB = CACHE/"capture.sqlite"
COLLECTOR_UNIVERSE = ROOT/"reports/three-month-replay/candles.json"
MINUTE = 60_000


def stamp(label):
    return int(datetime.fromisoformat(label).timestamp()*1000)


def capture_context():
    started = now()
    meta, rows = fetch("https://api.hyperliquid.xyz/info",body={"type":"metaAndAssetCtxs"})
    received = now()
    prices = []
    for asset, row in zip(meta["universe"],rows,strict=True):
        if not asset.get("isDelisted"):
            mark, oracle = float(row["markPx"]),float(row["oraclePx"])
            if mark>0 and oracle>0:
                prices.append([asset["name"],mark,oracle])
    return received, dict(request_ms=started, rows=prices)


def capture_news(batch):
    label = datetime.fromtimestamp(batch/1000,timezone.utc).strftime("%Y%m%d%H%M00")
    started = now()
    response = requests.get(f"{BASE}/{label}.gal.json.gz",timeout=(5,12))
    received = now()
    modified = response.headers.get("Last-Modified")
    record = dict(status=response.status_code,request_ms=started,modified_ms=None,stories=[])
    if response.status_code!=200:
        return received,record
    record["modified_ms"] = int(parsedate_to_datetime(modified).timestamp()*1000) if modified else None
    record["source_sha256"] = hashlib.sha256(response.content).hexdigest()
    for line in gzip.decompress(response.content).splitlines():
        item = eligible(json.loads(line))
        if item:
            record["stories"].append(item)
    return received,record


async def marks(store, stop):
    while now()<stop:
        tick = time.monotonic()
        try:
            receipt, payload = await asyncio.to_thread(capture_context)
            store.put("native_mark_oracle","mainnet",receipt,receipt,payload)
            store.flush()
        except (OSError, ValueError, KeyError) as exc:
            store.health("native_mark_oracle",type(exc).__name__)
        await asyncio.sleep(max(1.,10-(time.monotonic()-tick)))


async def news(store, stop):
    while now()<stop:
        current = now()//MINUTE*MINUTE
        for minutes in (5,20,45,90):
            batch = current-minutes*MINUTE
            if store.db.execute(
                "SELECT 1 FROM observation WHERE source='gal_success' AND symbol='all' AND event_ms=? LIMIT 1",
                (batch,)).fetchone():
                continue
            try:
                receipt, payload = await asyncio.to_thread(capture_news,batch)
                store.put("gal_success" if payload["status"]==200 else "gal_attempt","all",batch,receipt,payload)
            except (OSError, ValueError, KeyError) as exc:
                store.health("gal",type(exc).__name__)
        store.flush()
        await asyncio.sleep(max(1,(current+MINUTE-now())/1000))


async def candles(store, stop):
    """Keep the latest receipt-eligible and eventual observed candle for each minute."""
    allowed = set(json.loads(COLLECTOR_UNIVERSE.read_text())["symbols"])
    pending = {}
    last_flush = time.monotonic()

    def release(through, force=False):
        for key, (eligible, eventual) in list(pending.items()):
            symbol,opened = key
            deadline = (opened//300_000+1)*300_000+5000
            if through<=deadline and not force:
                continue
            if eligible is not None:
                recv,payload = eligible
                store.put("candle_asof",symbol,opened,recv,payload)
            recv,payload = eventual
            store.put("candle_observed",symbol,opened,recv,payload)
            del pending[key]
        store.flush()

    while now()<stop:
        try:
            _, context = await asyncio.to_thread(capture_context)
            symbols = [s for s,_,_ in context["rows"] if s in allowed]
            async with connect("wss://api.hyperliquid.xyz/ws",ping_interval=20,open_timeout=15,
                               max_size=4*1024**2) as websocket:
                for symbol in symbols:
                    await websocket.send(json.dumps(dict(method="subscribe",subscription=dict(
                        type="candle",coin=symbol,interval="1m"))))
                    await asyncio.sleep(.06)
                store.health("native_candles",f"subscribed {len(symbols)} symbols")
                while now()<stop:
                    try:
                        raw = await asyncio.wait_for(websocket.recv(),timeout=5)
                    except TimeoutError:
                        release(now())
                        continue
                    received = now()
                    message = json.loads(raw)
                    if message.get("channel")=="error":
                        raise ValueError("Venue rejected a candle subscription")
                    if message.get("channel")=="candle":
                        data = message["data"]
                        records = data if isinstance(data,list) else [data]
                        for row in records:
                            opened,symbol = row["t"],row["s"]
                            if symbol not in allowed or not received-15*MINUTE <= opened <= received:
                                continue
                            deadline = (opened//300_000+1)*300_000+5000
                            good,_ = pending.get((symbol,opened),(None,None))
                            if received<=deadline:
                                good = (received,row)
                            pending[symbol,opened] = (good,(received,row))
                    if time.monotonic()-last_flush>=3:
                        release(received)
                        last_flush=time.monotonic()
        except (OSError, ValueError, KeyError, WebSocketException) as exc:
            store.health("native_candles",type(exc).__name__)
            release(now())
            await asyncio.sleep(10)
    release(now(),force=True)


async def run(db,stop,seconds):
    store = Archive(db)
    try:
        await asyncio.wait_for(asyncio.gather(marks(store,stop),news(store,stop),candles(store,stop)),timeout=seconds)
    except TimeoutError:
        pass
    finally:
        store.flush()
        store.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=DB)
    parser.add_argument("--seconds",type=float)
    args = parser.parse_args()
    spec = json.loads((HERE/"protocol.json").read_text())
    asyncio.run(run(args.db,stamp(spec["collect_until"]),args.seconds))


if __name__=="__main__":
    main()
