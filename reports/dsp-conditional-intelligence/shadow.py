"""Isolated Hyperliquid public-data shadow recorder. It sends subscriptions and heartbeat only."""
import argparse
import asyncio
from collections import defaultdict,deque
from dataclasses import dataclass,field
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time

from rules import CFG,COINS,HERE,BAR,SLOT,LAG,DELAYS,HOLD,DAY,epoch,state,book_features,leader_signal,flow_signal,opportunity

BASE=HERE.parents[1]/".runtime/dsp-v3/conditional-intelligence"
MIN=60000
WARMUP=epoch("warmup_utc")
START=epoch("start_utc")
END=epoch("end_utc")
TYPES=("trades","l2Book","activeAssetCtx")
SCHEMA="""
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS health (time_ms INTEGER, state TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bucket (
    boundary INTEGER, coin TEXT, body TEXT NOT NULL, PRIMARY KEY(boundary,coin)
);
CREATE TABLE IF NOT EXISTS quotes (
    due INTEGER, coin TEXT, body TEXT NOT NULL, PRIMARY KEY(due,coin)
);
CREATE TABLE IF NOT EXISTS slots (
    origin INTEGER PRIMARY KEY, body TEXT NOT NULL
);
"""


def now():
    return time.time_ns()//1000000


def encode(z):
    return json.dumps(z,sort_keys=True,separators=(",",":"),allow_nan=False)


def verify_seal():
    receipt=json.loads((HERE/"FROZEN.json").read_text())
    for name,value in receipt["sha256"].items():
        if hashlib.sha256((HERE/name).read_bytes()).hexdigest()!=value:
            raise RuntimeError(f"Sealed file changed: {name}")
    assert receipt["seal_ms"]<WARMUP<START<END
    import importlib.metadata
    if importlib.metadata.version("websockets")!=receipt["websockets_version"]:
        raise RuntimeError("The recorder dependency differs from the frozen build")
    return hashlib.sha256((HERE/"FROZEN.json").read_bytes()).hexdigest()


@dataclass
class TradeBin:
    count:int=0
    buy:float=0.
    sell:float=0.
    last_ms:int=-1
    last_receipt:int=-1
    close:float|None=None
    seen:set=field(default_factory=set)

    def push(self,t,receipt,tid,px,sz,side):
        if (t,tid) in self.seen:
            return False
        self.seen.add((t,tid))
        self.count+=1
        if side=="B":
            self.buy+=px*sz
        else:
            self.sell+=px*sz
        if t>=self.last_ms:
            self.last_ms=t
            self.close=px
        self.last_receipt=max(self.last_receipt,receipt)
        return True

    def snapshot(self):
        return {k:getattr(self,k) for k in ("count","buy","sell","last_ms","last_receipt","close")}


class Recorder:
    def __init__(self,path,seal):
        self.db=sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)
        existing=self.db.execute("SELECT value FROM metadata WHERE key='seal_sha256'").fetchone()
        if existing and existing[0]!=seal:
            raise RuntimeError("Archive belongs to a different registration")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES('seal_sha256',?)",(seal,))
        self.bins=defaultdict(TradeBin)
        self.books=defaultdict(lambda:deque(maxlen=80))
        self.ctx=defaultdict(lambda:deque(maxlen=80))
        self.clock=0
        self.acked={}
        self.last_message=0
        self.frame_clock=deque(maxlen=4096)
        self.stats=defaultdict(int)
        self.healthy=False

    def health(self,kind,**detail):
        with self.db:
            self.db.execute("INSERT INTO health VALUES(?,?,?)",(now(),kind,encode(detail)))

    def start_stream(self,receipt):
        self.clock=receipt
        self.healthy=True
        self.acked.clear()
        self.frame_clock.clear()
        self.books.clear()
        self.ctx.clear()

    def stop_stream(self):
        self.clock=0
        self.healthy=False
        self.acked.clear()

    def ingest(self,msg,receipt):
        self.last_message=receipt
        self.frame_clock.append(receipt)
        ch=msg.get("channel")
        d=msg.get("data")
        if ch=="subscriptionResponse" and isinstance(d,dict):
            sub=d.get("subscription",{})
            key=(sub.get("type"),sub.get("coin"))
            if key[0] in TYPES and key[1] in COINS:
                self.acked.setdefault(key,receipt)
        elif ch=="trades" and isinstance(d,list):
            for r in d:
                try:
                    c,t,tid,s=r["coin"],int(r["time"]),int(r["tid"]),r["side"]
                    px,sz=float(r["px"]),float(r["sz"])
                except (KeyError,ValueError,TypeError):
                    self.stats["malformed_trade"]+=1
                    continue
                if c not in COINS or s not in {"A","B"} or not all(math.isfinite(x) and x>0 for x in (px,sz)):
                    self.stats["malformed_trade"]+=1
                    continue
                if not math.isfinite(px*sz):
                    self.stats["malformed_trade"]+=1
                    continue
                if not (WARMUP<=t<END and self.clock<=t<=receipt and receipt<END):
                    self.stats["outside_stream_trade"]+=1
                    continue
                b=t//BAR*BAR
                if receipt>b+BAR+LAG:
                    self.stats["late_trade"]+=1
                    continue
                if not self.bins[(b,c)].push(t,receipt,tid,px,sz,s):
                    self.stats["duplicate_trade"]+=1
        elif ch=="l2Book" and isinstance(d,dict) and d.get("coin") in COINS:
            c=d["coin"]
            try:
                t=int(d["time"])
                bid,ask=d["levels"][0][0],d["levels"][1][0]
                z=dict(event=t,received=receipt,bid=float(bid["px"]),ask=float(ask["px"]),
                       bid_size=float(bid["sz"]),ask_size=float(ask["sz"]))
                if not 0<t<=receipt or book_features(z) is None:
                    self.stats["invalid_book"]+=1
                    return
            except (TypeError,KeyError,IndexError,ValueError):
                self.stats["invalid_book"]+=1
                return
            self.books[c].append(z)
        elif ch=="activeAssetCtx" and isinstance(d,dict) and d.get("coin") in COINS:
            c=d["coin"]
            try:
                f,oi,mark=(float(d["ctx"][k]) for k in ("funding","openInterest","markPx"))
                if not all(math.isfinite(x) for x in (f,oi,mark)) or oi<0 or mark<=0:
                    raise ValueError()
            except (TypeError,KeyError,ValueError):
                self.stats["invalid_context"]+=1
                return
            self.ctx[c].append(dict(received=receipt,indicative_funding=f,open_interest_native=oi,mark=mark))

    def quote(self,c,due):
        threshold=CFG["quote_max_age_seconds"]*1000
        ok=[q for q in self.books[c] if 0<=due-q["event"]<=threshold and q["received"]<=due]
        return max(ok,key=lambda q:(q["event"],q["received"])) if self.healthy and ok else None

    def context(self,c,due):
        for x in reversed(self.ctx[c]):
            if 0<=due-x["received"]<=CFG["context_max_age_seconds"]*1000:
                return x if self.healthy else None
        return None

    def freeze_bucket(self,boundary,due,scheduled):
        begin=boundary-BAR
        last=next((x for x in reversed(self.frame_clock) if x<=due),0)
        enough=self.healthy and 0<self.clock<=begin and 0<=due-last<=CFG["trade_health_seconds"]*1000
        for c in COINS:
            tmp=self.bins.pop((begin,c),TradeBin())
            ack=self.acked.get(("trades",c))
            full=bool(scheduled and enough and ack and ack<=begin)
            payload=tmp.snapshot() if full else {}
            payload.update(usable=full,asof=due,transport_start=self.clock if full else None)
            self.db.execute("INSERT OR IGNORE INTO bucket VALUES(?,?,?)",(boundary,c,encode(payload)))
        self.bins={k:v for k,v in self.bins.items() if k[0]>=boundary}
        self.bins=defaultdict(TradeBin,self.bins)

    def histories(self,boundary):
        all_=defaultdict(dict)
        for t,c,x in self.db.execute("SELECT boundary,coin,body FROM bucket WHERE boundary>=? AND boundary<=?",
                                      (boundary-72*BAR,boundary)):
            all_[c][t]=json.loads(x)
        out={}
        for c in COINS:
            past=all_[c]
            z=[past.get(i,{}) for i in range(boundary-72*BAR,boundary+1,BAR)]
            closes=[v.get("close") if v.get("usable") else None for v in z]
            returns=[10000*math.log(b/a) if a is not None and b is not None else None
                     for a,b in zip(closes,closes[1:])]
            out[c]=returns,z[-1]
        return out

    def decision(self,boundary,due,scheduled):
        if not scheduled:
            payload=dict(clock=due,dispatch=None,status="missed_clock",features={},choices={})
        else:
            latest=self.histories(boundary)
            lead=[latest[k][0][-2] for k in CFG["leaders"]]
            features={}
            for c,(history,last) in latest.items():
                s=state(history)
                book=self.quote(c,due)
                q=book_features(book)
                signal=leader_signal(lead,history[-1],c)
                net_flow=flow_signal(last) if last.get("usable") else None
                eligible=bool(s is not None and q and q["spread_bps"]<=CFG["decision_max_spread_bps"]
                              and q["depth"]>=CFG["minimum_quote_depth_usdc"])
                features[c]=dict(state=s,leadership=signal,flow=net_flow,eligible=eligible,book=book,liquidity=q,
                                 context=self.context(c,due),trade=last)
            payload=dict(clock=due,dispatch=now(),status="captured",features=features,choices=opportunity(features))
        self.db.execute("INSERT OR IGNORE INTO slots VALUES(?,?)",(boundary,encode(payload)))

    def tick(self,due,called):
        boundary=due-LAG
        scheduled=0<=called-due<=CFG["scheduler_nudge_seconds"]*1000
        with self.db:
            if boundary%BAR==0:
                self.freeze_bucket(boundary,due,scheduled)
            if boundary>=START and boundary<END and boundary%SLOT==0:
                self.decision(boundary,due,scheduled)
            if boundary>=START and boundary%SLOT in range(MIN,18*MIN,MIN):
                for coin in COINS:
                    book=self.quote(coin,due) if scheduled else None
                    self.db.execute("INSERT OR IGNORE INTO quotes VALUES(?,?,?)",(due,coin,encode(book)))
            self.db.execute("INSERT INTO metadata VALUES('last_tick',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                            (str(due),))

    def status(self):
        return {k:int(v) for k,v in self.stats.items()}


async def feed(rec):
    import websockets
    backoff=10
    while now()<END:
        try:
            async with websockets.connect(CFG["stream"],open_timeout=15,close_timeout=4,
                                          ping_interval=None,max_size=2**21,max_queue=48) as ws:
                rec.start_stream(now())
                for ch in TYPES:
                    for coin in COINS:
                        await ws.send(encode(dict(method="subscribe",subscription=dict(type=ch,coin=coin))))
                rec.health("connected",requested=len(TYPES)*len(COINS))
                ping=0
                ack_notice=0
                while now()<END:
                    t=now()
                    if not ping or t-ping>=25000:
                        await ws.send('{"method":"ping"}')
                        ping=t
                    try:
                        message=await asyncio.wait_for(ws.recv(),timeout=12)
                    except asyncio.TimeoutError:
                        if now()-max(rec.last_message,rec.clock)>45000:
                            raise TimeoutError("feed quiet")
                        continue
                    rec.ingest(json.loads(message),now())
                    length=len(rec.acked)
                    if length==len(COINS)*len(TYPES) and not ack_notice:
                        rec.health("subscriptions_verified",count=length)
                        ack_notice=1
                        backoff=10
        except (OSError,ValueError,TimeoutError,websockets.WebSocketException) as e:
            rec.health("stream_reset",error=type(e).__name__,subscriptions=len(rec.acked),stats=rec.status())
            rec.stop_stream()
            await asyncio.sleep(backoff)
            backoff=min(60,backoff*2)
        finally:
            rec.stop_stream()


async def collect(path):
    if now()>=END:
        if path.exists():
            rec=Recorder(path,verify_seal())
            if not rec.db.execute("SELECT 1 FROM health WHERE state='end_reached'").fetchone():
                rec.health("end_reached",status="closed after downtime",censor="unrecorded slots stay missing")
            rec.db.close()
        return
    rec=Recorder(path,verify_seal())
    rec.health("started")
    task=asyncio.create_task(feed(rec))
    try:
        # Keep the connection observable while no sealed market observation is admitted.
        while now()<WARMUP:
            await asyncio.sleep(min(30,(WARMUP-now())/1000))
        saved=rec.db.execute("SELECT value FROM metadata WHERE key='last_tick'").fetchone()
        due=(int(saved[0])+MIN) if saved else WARMUP+LAG
        while due<END+LAG:
            tick=now()
            if tick<due:
                await asyncio.sleep(min(.5,(due-tick)/1000))
                continue
            rec.tick(due,called=tick)
            if due%SLOT==LAG:
                rec.health("clock_heartbeat",last_tick=due,subscriptions=len(rec.acked),stats=rec.status())
            due+=MIN
            await asyncio.sleep(0)
        rec.health("end_reached")
    finally:
        task.cancel()
        rec.db.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=BASE/"shadow.sqlite3")
    args=parser.parse_args()
    args.db.parent.mkdir(exist_ok=True,parents=True)
    asyncio.run(collect(args.db))


if __name__=="__main__":
    main()
