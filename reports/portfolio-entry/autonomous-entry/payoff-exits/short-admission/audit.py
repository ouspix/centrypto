"""Reconcile the short-admission ledgers and bound recorded trade-path uncertainty."""

import argparse
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3

import joblib
import numpy as np

from run import FUNDING, HERE, Market, WINDOWS, file_hash, iso, load, save_json
from audit_outcomes import independent_equity, ranges, valid
from autonomous_replay import CUTOFF, minute
from settings import FEE, HOUR, MINUTE, MODES, START
from source_data import DB
from verify_autonomous import check_trade


def paths_for(trade, market):
    entry, end, asset = (trade[k] for k in ("entry", "end", "asset"))
    candles = market.raw[asset, entry:end]
    gaps = ranges(~valid(candles[:, :4]).all(axis=1), entry)
    flat = (candles[:, 4] == 0) & valid(candles[:, 0]) & (candles[:, :4] == candles[:, :1]).all(axis=1)
    return gaps, int(flat.sum())


def read_capture(wanted):
    data, info = {}, {}
    if not DB.is_file():
        return data, {"status": "unavailable"}
    try:
        with sqlite3.connect(DB.as_uri()+"?mode=ro", uri=True, timeout=8) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            for symbol, keys in sorted(wanted.items()):
                values = {}
                sql = ("SELECT open_at,o,h,l,c,v,origin,source FROM best_candle "
                       "WHERE symbol=? AND open_at BETWEEN ? AND ? ORDER BY open_at")
                for row in db.execute(sql,(symbol, START+min(keys)*MINUTE, START+max(keys)*MINUTE)):
                    tick = minute(row[0])
                    if tick in keys and (row[0]-START) % MINUTE == 0:
                        values.setdefault(tick, tuple(row[1:]))
                data[symbol] = values
            last_candle = db.execute("SELECT max(open_at), max(received_at) FROM candle WHERE symbol='BTC'").fetchone()
            samples = db.execute("SELECT source_at,captured_at,payload_gzip FROM context WHERE stream='market_snapshot' "
                                 "AND source_at>=? LIMIT 100",(WINDOWS["final"][-1],))
            schema = []
            for at, captured, payload in samples:
                obj = json.loads(gzip.decompress(payload))
                if obj.get("network") == "mainnet":
                    fields = json.loads(obj["dataJson"])["instruments"]
                    if fields:
                        schema = sorted(set().union(*(row.keys() for row in fields)))
                        break
            info = dict(status="queried_read_only", btc_latest_candle=iso(last_candle[0]),
                        btc_latest_receipt=iso(last_candle[1]), sample_market_snapshot_fields=schema,
                        captured_rows=sum(map(len,data.values())))
    except sqlite3.Error as exc:
        return {}, {"status": "query_failed", "error": str(exc)}
    contents = json.dumps(data, sort_keys=True, separators=(",", ":"))
    info["matched_capture_sha256"] = hashlib.sha256(contents.encode()).hexdigest()
    info["path"] = str(DB)
    return data,info


def no_trade(row):
    return row is not None and row[4] == 0 and row[0] > 0 and row[0] == row[1] == row[2] == row[3]


def trade_candle(row):
    return row is not None and bool(valid(np.asarray(row[:5])).all()) and row[1] == max(row[:4]) and row[2] == min(row[:4])


def candidate_prices(trade, market, gaps, capture, through):
    """Alternatives conditional on first touch and execution at either barrier."""
    entry, final, asset = (trade[k] for k in ("entry","end","asset"))
    _, slip = MODES[trade["mode"]]
    gross, qty, paid = trade["size"], trade["qty"], trade["paid"]
    _, flow, _ = market.asset(asset)
    start_hour = entry//60+1
    minimum = maximum = trade["net"]
    recovered, gaps_left, gap_no_trade, crossing = [], [], [], []
    for lo,hi in gaps:
        for tick in range(lo,hi):
            row = capture.get(tick)
            if no_trade(row):
                gap_no_trade.append(tick)
                continue
            if trade_candle(row):
                recovered.append(tick)
                if row[1] >= trade["stop"]:
                    triggers = [max(trade["stop"],row[0])]
                elif row[2] <= trade["target"]:
                    triggers = [trade["target"]]
                else:
                    continue
                crossing.append(tick)
            else:
                gaps_left.append(tick)
                triggers = [trade["target"],trade["stop"]]
            end = tick+1
            stop_hour = (end - int(end == through))//60+1
            carry = qty * (flow[stop_hour] - flow[start_hour])
            for trigger in triggers:
                sold = trigger*(1+slip)
                net = qty*(paid-sold) - FEE*(gross+qty*sold) + carry
                minimum = min(minimum,net)
                maximum = max(maximum,net)
            if crossing:
                break
        if crossing:
            break
    return (minimum,maximum,len(recovered),len(gap_no_trade),len(gaps_left),crossing)


def audit_trade(trade, market, mark, rates, gaps, flat, capture):
    through = minute(mark)
    check_trade(trade,market,through,True)
    entry, end, asset = (trade[k] for k in ("entry","end","asset"))
    np.testing.assert_allclose([trade["target"]/trade["paid"],trade["stop"]/trade["paid"]],[.95,1.035])
    _, _, missing = market.asset(asset)
    lo = entry//60+1
    hi = (end-int(end==through))//60+1
    missing_hours = np.flatnonzero(np.diff(missing[lo:hi+1]))+lo
    assert len(missing_hours) == trade["missing_funding"]
    rates_for_trade = rates.get(trade["symbol"],{})
    missing_rates, without_proxy = [], []
    supported_carry_delta = 0.
    for hour in missing_hours:
        stamp = START + int(hour)*HOUR
        rate = rates_for_trade.get(stamp)
        if rate is None or not np.isfinite(rate):
            missing_rates.append(iso(stamp))
            continue
        observations = []
        for tick in range(60*hour-5,60*hour+1):
            raw_open = market.raw[asset,tick,0]
            if valid(raw_open):
                observations.append(float(raw_open))
            elif trade_candle(capture.get(tick)):
                observations.append(capture[tick][0])
        if observations:
            supported_carry_delta += trade["qty"]*rate*observations[-1]
        else:
            without_proxy.append(iso(stamp))
    cutoff_age = end - trade["price_observed_minute"]
    lo, hi, recovered, no_activity, unknown, crossing = candidate_prices(trade,market,gaps,capture,through)
    return dict(stage=trade["stage"], arm=trade["arm"], mode=trade["mode"], symbol=trade["symbol"],
                decision=iso(trade["decision"]), entry=iso(START+entry*MINUTE), end=iso(START+end*MINUTE),
                reason=trade["reason"], ledger_net=trade["net"],
                gaps=[[iso(START+a*MINUTE),iso(START+b*MINUTE)] for a,b in gaps],
                raw_missing_minutes=sum(b-a for a,b in gaps), observed_flat_minutes=flat,
                recovered_positive_volume_minutes=recovered, recovered_flat_zero_volume_minutes=no_activity,
                unresolved_path_minutes=unknown, first_recovered_crossing=None if not crossing else iso(START+crossing[0]*MINUTE),
                funding_missing_hours=[iso(START+int(hour)*HOUR) for hour in missing_hours],
                funding_rate_unobserved=missing_rates, funding_price_proxy_unobserved=without_proxy,
                supported_funding_proxy_attribution_usd=supported_carry_delta,
                cutoff_quote_age_minutes=cutoff_age, conditional_range_usd=[lo,hi])


def summary(records):
    groups = {
        "any_uncertainty": lambda r: r["unresolved_path_minutes"] or r["first_recovered_crossing"]
                                      or r["funding_missing_hours"] or r["cutoff_quote_age_minutes"],
        "any_raw_path_gap": lambda r: r["raw_missing_minutes"],
        "unresolved_path": lambda r: r["unresolved_path_minutes"],
        "recovered_earlier_crossing": lambda r: r["first_recovered_crossing"],
        "incomplete_funding": lambda r: r["funding_missing_hours"],
        "stale_cutoff_quote": lambda r: r["cutoff_quote_age_minutes"],
    }
    by_issue = {}
    for label, check in groups.items():
        flagged = [r for r in records if check(r)]
        by_issue[label] = dict(trades=len(flagged), net=sum(r["ledger_net"] for r in flagged),
                              winnings=sum(max(0.,r["ledger_net"]) for r in flagged),
                              losses=sum(min(0.,r["ledger_net"]) for r in flagged))
    return dict(trades=len(records), net=sum(r["ledger_net"] for r in records), by_issue=by_issue,
                observed_flat_minutes=sum(r["observed_flat_minutes"] for r in records),
                recovered_trade_minutes=sum(r["recovered_positive_volume_minutes"] for r in records),
                recovered_no_trade_minutes=sum(r["recovered_flat_zero_volume_minutes"] for r in records),
                unresolved_path_minutes=sum(r["unresolved_path_minutes"] for r in records),
                missing_funding_hours=sum(len(r["funding_missing_hours"]) for r in records),
                missing_rate_hours=sum(len(r["funding_rate_unobserved"]) for r in records),
                funded_hours_without_proxy=sum(len(r["funding_price_proxy_unobserved"]) for r in records),
                supported_funding_proxy_attribution_usd=sum(r["supported_funding_proxy_attribution_usd"] for r in records),
                oldest_cutoff_quote_minutes=max((r["cutoff_quote_age_minutes"] for r in records), default=0),
                conditional_fixed_fill_book_range_usd=[sum(r["conditional_range_usd"][i] for r in records) for i in (0,1)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=HERE)
    args = parser.parse_args()
    out = args.out
    market, rates = Market(), joblib.load(FUNDING)
    grouped, wanted, paths, checks = {}, defaultdict(set), {}, {}
    for stage, (_, begin, stop, mark) in WINDOWS.items():
        report = load(out/f"{stage}.json")
        ledger = out/f"{stage}-trades.jsonl.gz"
        assert file_hash(ledger)==report["ledger_sha256"]
        books = defaultdict(list)
        with gzip.open(ledger,"rt") as source:
            for line in source:
                trade=json.loads(line)
                assert begin <= trade["decision"] < stop and trade["sign"] == -1
                books[trade["arm"],trade["mode"]].append(dict(trade,stage=stage))
        for arm, modes in report["books"].items():
            for mode, metrics in modes.items():
                trades=books[arm,mode]
                assert len(trades)==metrics["closes"] and sum(t["net"]>0 for t in trades)==metrics["wins"]
                np.testing.assert_allclose(sum(t["net"] for t in trades),metrics["net"],atol=1e-7,rtol=0.)
                if arm not in ("gate","constant"):
                    continue
                key=stage+"/"+arm+"/"+mode
                reconstructed=independent_equity(market,trades,begin,mark)
                np.testing.assert_allclose([metrics["net"],metrics["max_drawdown"]],
                                           [reconstructed["net"],reconstructed["max_drawdown"]],atol=1e-7,rtol=0.)
                grouped[key]=trades
                for t in trades:
                    identity=(key,t["decision"],t["asset"])
                    gaps,flat=paths_for(t,market)
                    paths[identity]=(gaps,flat)
                    for a,b in gaps:
                        wanted[t["symbol"]].update(range(a,b))
                    if t["missing_funding"]:
                        _,_,missing=market.asset(t["asset"])
                        a=t["entry"]//60+1
                        b=(t["end"]-int(t["end"]==minute(mark)))//60+1
                        for hour in np.flatnonzero(np.diff(missing[a:b+1]))+a:
                            wanted[t["symbol"]].update(range(int(hour)*60-5,int(hour)*60+1))
        checks[stage]=dict(books=len(books), reconciled_fills=sum(map(len,books.values())), ledger_sha256=file_hash(ledger))
    evidence = out / "capture-evidence.json.gz"
    if evidence.exists():
        with gzip.open(evidence,"rt",encoding="utf-8") as source:
            saved = json.load(source)
        capture = {symbol:{int(tick):row for tick,row in rows.items()} for symbol,rows in saved["rows"].items()}
        info = saved["info"]
    else:
        capture, info = read_capture(wanted)
        if info["status"] == "queried_read_only":
            with evidence.open("wb") as raw, gzip.GzipFile(fileobj=raw,filename="",mtime=0,mode="wb") as writer:
                writer.write(json.dumps(dict(info=info,rows=capture),allow_nan=False).encode())
    if evidence.exists():
        info = dict(info, evidence_sha256=file_hash(evidence))
    print("local capture",info,flush=True)
    results={}
    path=out/"execution-audit.jsonl.gz"
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw,filename="",mtime=0,mode="wb") as writer:
        for key,trades in grouped.items():
            mark=WINDOWS[key.split("/")[0]][-1]
            records=[]
            for t in trades:
                gaps,flat=paths[key,t["decision"],t["asset"]]
                record=audit_trade(t,market,mark,rates,gaps,flat,capture.get(t["symbol"],{}))
                writer.write((json.dumps(record,allow_nan=False)+"\n").encode())
                records.append(record)
            results[key]=summary(records)
    save_json(out/"execution-audit.json",dict(reconciliation=checks,capture=info,books=results,
              detailed_ledger_sha256=file_hash(path), auditor_sha256=file_hash(Path(__file__))))
    print("audit complete",sum(r["trades"] for r in results.values()),"gate and constant fills",flush=True)


if __name__ == "__main__":
    main()
