"""Build causal forward inputs from the native candle and publication archives."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sqlite3
import sys
import zlib

import numpy as np

from shadow_capture import DB as OBSERVATIONS, CACHE

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from run import SYMBOLS
from settings import BAR, DAY, HOUR, MINUTE, iso, ms, slug
from autonomous_data import META, STORIES
from market_features import feature_matrix, price_features
from payoff_history import LAGS
from publication_news import PublicationWindows, legacy
from story_archive import canonical_url, fingerprint
from assets import normalize
from public_archive import DEFAULT_DB as PUBLIC


def readonly(path,immutable=False):
    params = "?mode=ro&immutable=1" if immutable else "?mode=rw"
    connection = sqlite3.connect(path.as_uri()+params,uri=True,timeout=15)
    connection.execute("PRAGMA query_only=ON")
    connection.execute("PRAGMA temp_store=MEMORY")
    return connection


def candles(db, symbol, origin, mark):
    """Build two views of native candle updates with the original receipt cutoff."""
    length = (mark-origin)//MINUTE+1
    asof = np.full((length,5),np.nan)
    receipt = np.zeros(length,dtype="i8")
    truth = asof.copy()
    query = """SELECT event_ms,received_ms,payload FROM observation WHERE source=?
               AND symbol=? AND event_ms>=? AND event_ms<=? ORDER BY event_ms,received_ms"""
    for source, target in (("candle_asof",asof),("candle_observed",truth)):
        for at,received,payload in db.execute(query,(source,symbol,origin,mark)):
            if (at-origin)%MINUTE!=0:
                continue
            row = json.loads(zlib.decompress(payload))
            if row["t"]!=at or row["s"]!=symbol:
                raise ValueError("Candle content disagrees with the receipt index")
            values = [float(row[k]) for k in ("o","h","l","c","v")]
            if not np.isfinite(values).all() or min(values[:4])<=0 or values[4]<0:
                continue
            i = (at-origin)//MINUTE
            if source=="candle_asof":
                if received>(at//BAR+1)*BAR+5000:
                    continue
                receipt[i] = received
            target[i] = values
    return asof,receipt,truth


def load_news(db, begin, end):
    query = """SELECT event_ms,received_ms,payload FROM observation WHERE source='gal_success'
               AND symbol='all' AND received_ms>=? AND received_ms<? ORDER BY received_ms,event_ms"""
    index = legacy.AssetIndex(SYMBOLS)
    urls, seen, batches, output = set(),{},[],[]
    with gzip.open(STORIES,"rt",encoding="utf-8") as f:
        for line in f:
            urls.add(json.loads(line)["url"])
    for batch,recv,payload in db.execute(query,(begin-DAY,end)):
        data = json.loads(zlib.decompress(payload))
        modified = data["modified_ms"] or batch
        archive_available = max(batch,modified,recv)
        if archive_available < end:
            batches.append(archive_available)
        for item in data["stories"]:
            url = canonical_url(item["url"])
            pub = legacy_time(item["publication"])
            if url is None or pub is None:
                continue
            ready = max(archive_available,pub)
            if ready >= end or ready >= pub+DAY:
                continue
            title, desc = normalize(item["title"]),normalize(item["description"])
            output.append((ready,batch,url,pub,title,desc,index.match(title+" "+desc)))
    stories = []
    for ready,batch,url,pub,title,desc,symbols in sorted(output,key=lambda r:r[:3]):
        if url in urls:
            continue
        urls.add(url)
        key = fingerprint(title,desc)
        if ready-seen.get(key,0)<DAY:
            continue
        seen[key] = ready
        if symbols:
            stories.append(dict(url=url,publication_utc=iso(pub),available_utc=iso(ready),
                                 expiry_utc=iso(pub+DAY),asset_symbols=list(symbols)))
    return stories,np.array(sorted(set(batches)),dtype="i8")


def legacy_time(value):
    from story_archive import parsed_time
    return parsed_time(value)


def causal_inputs(asof, origin, begin, end, stories, batches):
    stop = (end-origin)//BAR*5
    btc,eth = (price_features(asof[SYMBOLS.index(symbol),:stop]) for symbol in ("BTC","ETH"))
    times = origin+(np.arange(len(btc["close"]))+1)*BAR+5000
    latest = np.searchsorted(batches,times,side="right")-1
    covered = np.zeros(len(times),dtype=bool)
    positions = np.flatnonzero(latest>=0)
    covered[positions] = times[positions]-batches[latest[positions]]<=HOUR
    age = np.cumsum(np.r_[0,covered])
    rolling_news = np.r_[np.zeros(LAGS-1,dtype=bool), (age[LAGS:]-age[:-LAGS])==LAGS]
    eligible_time = (times>=begin)&(times<end)&rolling_news
    windows = PublicationWindows(stories)
    def lagged_return(close):
        return np.log(close/np.r_[np.nan,close[:-1]])
    bret,eret = lagged_return(btc["close"]),lagged_return(eth["close"])
    parts, matrices, history = [],[],[]
    stats = Counter()
    for i,s in enumerate(SYMBOLS):
        local = price_features(asof[i,:stop])
        full = np.cumsum(np.r_[0,local["complete"]])
        width = DAY//BAR
        indices = np.flatnonzero(full[width:]-full[:-width]==width)+width-1
        stats["price_eligible"] += int(np.count_nonzero((times[indices]>=begin)&(times[indices]<end)))
        bars = indices[eligible_time[indices]]
        if not len(bars):
            continue
        opening,high,low,close,volume = local["a"].T
        previous = np.r_[np.nan,close[:-1]]
        flags = windows.flags(s,times)
        snapshot = feature_matrix(local,btc,eth)
        x = np.column_stack((snapshot,flags)).astype("f4")
        seq = np.column_stack((np.log(opening/previous),lagged_return(close),np.log(high/opening),
                               np.log(low/opening),np.log(close/opening),np.log1p(close*volume),
                               bret,eret,flags)).astype("f4")
        meta = np.empty(len(bars),dtype=META)
        meta["at"],meta["asset"],meta["reference"],meta["turnover"] = (
            times[bars],i,close[bars],local["volume"][bars])
        parts.append(meta)
        matrices.append(x[bars])
        history.append(seq[bars[:,None]+np.arange(1-LAGS,1)])
    stats["covered_decision_ticks"] = int(eligible_time.sum())
    stats["scheduled_decision_ticks"] = int(((times>=begin)&(times<end)).sum())
    stats["covered_source_batches"] = len(batches)
    if not parts:
        raise ValueError(f"No supported forward decisions. Coverage: {dict(stats)}")
    meta = np.concatenate(parts)
    order = np.lexsort((meta["asset"],meta["at"]))
    return meta[order],np.concatenate(matrices)[order],np.concatenate(history)[order], dict(stats)
