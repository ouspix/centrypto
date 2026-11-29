"""Freeze and evaluate one receipt-aware prospective short-admission experiment."""
import argparse
import fcntl
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import zlib

import numpy as np

from sources import (CACHE, DAY, HOUR, MINUTE, OBSERVATIONS, PUBLIC,
                     SYMBOLS, candles, causal_inputs, load_news, readonly, iso, ms)
from run import HERE as SHORT_REPORT
from run import MODES, Market, Schedule, file_hash, fixed_levels, interval, load, load_model
from run import metrics, predict, replay, save_json, torch, volatility
from payoff_models import market_batch, tensor
from shadow_market import ForwardMarket, archive_rates

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
PROTOCOL = HERE/"protocol.json"
LOCK = HERE/"lock.json"
CHECKPOINT = HERE.parents[1]/"results/ordered-neural.pt"
OUTPUT = CACHE/"valuation"


def timestamp():
    return int(datetime.now(timezone.utc).timestamp()*1000)


def sources_to_lock():
    files = [HERE/name for name in ("evaluate.py","sources.py","shadow_market.py","shadow_capture.py",
             "calibrate.py","protocol.json","protocol.md","calibration.json","verify_forward.py",
             "centrypto-ordered-short-capture.service","centrypto-ordered-short-valuation.service",
             "centrypto-ordered-short-valuation.timer")]
    files.extend((CHECKPOINT,SHORT_REPORT/"run.py",SHORT_REPORT/"final.json"))
    files.extend(SHORT_REPORT.parent/name for name in ("payoff_replay.py","payoff_models.py",
                 "payoff_data.py","payoff_history.py","frozen-diagnostics/replay_controls.py"))
    portfolio = SHORT_REPORT.parents[2]
    files.extend(portfolio/name for name in ("settings.py","book.py","autonomous-entry/autonomous_replay.py",
                 "autonomous-entry/autonomous_data.py","bracket-exits/desk_replay.py",
                 "bracket-exits/selection.json","bracket-exits/desk-mandate.json","news-timing/publication_news.py"))
    files.extend(ROOT/"reports"/name for name in ("three-month-replay/market_features.py",
                 "three-month-replay/config.py","three-month-replay/candles.json",
                 "continuous-entry-value/examples.py","three-month-replay/source_data.py",
                 "gdelt-news-backfill/ingest.py","gdelt-news-backfill/story_archive.py",
                 "gdelt-news-backfill/assets.py","capped-entry-value/public_archive.py",
                 "ridge-news-selection/features.py"))
    return {str(path.relative_to(ROOT)):file_hash(path) for path in files}


def freeze(spec):
    if LOCK.exists() or timestamp()>=ms(spec["entry_start"]):
        raise ValueError("Freeze is allowed once before the recorded entry boundary")
    assert file_hash(CHECKPOINT)==spec["checkpoint"]
    assert load(HERE/"calibration.json")["pre_window_results_sha256"]==file_hash(SHORT_REPORT/"final.json")
    save_json(LOCK,dict(created=iso(timestamp()),window=spec,files=sources_to_lock()))


def check_lock(spec):
    saved = load(LOCK)
    assert saved["window"]==spec and ms(saved["created"])<ms(spec["entry_start"])
    assert sources_to_lock()==saved["files"], "Frozen runtime or sources have changed"


def health(spec):
    summary = {"entry_start":spec["entry_start"],"valuation":spec["valuation"]}
    with readonly(OBSERVATIONS) as db:
        for key in ("native_mark_oracle","candle_asof","candle_observed","gal_success","gal_attempt"):
            count,latest = db.execute("SELECT count(*),max(received_ms) FROM observation WHERE source=?",(key,)).fetchone()
            summary[key] = dict(count=count,latest_receipt=iso(latest) if latest is not None else None)
    print(json.dumps(summary,indent=2))


class ForecastInputs:
    def __init__(self,decisions,features,history):
        from autonomous_data import BASE_COLUMNS
        self.data=SimpleNamespace(decisions=decisions,market=features,manifest={"columns":BASE_COLUMNS})
        self.history=history

    def batch(self,rows,scale,ordered,news):
        assert ordered and not news
        x,bars = market_batch(self.data.market[rows],self.history[rows],scale)
        return tensor(x),bars


def stage_market(begin,end,mark):
    origin = begin-2*DAY
    shape = (len(SYMBOLS),(mark-origin)//MINUTE+1,5)
    OUTPUT.mkdir(parents=True,exist_ok=True)
    truth = np.lib.format.open_memmap(OUTPUT/"traded.npy",mode="w+",dtype="f8",shape=shape)
    asof = np.lib.format.open_memmap(OUTPUT/"asof.npy",mode="w+",dtype="f8",shape=shape)
    receipts = np.lib.format.open_memmap(OUTPUT/"receipts.npy",mode="w+",dtype="i8",shape=shape[:2])
    rates = {}
    with readonly(OBSERVATIONS) as db, readonly(PUBLIC) as public:
        for i,symbol in enumerate(SYMBOLS):
            asof[i],receipts[i],truth[i] = candles(db,symbol,origin,mark)
            rates[i] = archive_rates(public,symbol,origin,mark)
    truth.flush()
    asof.flush()
    receipts.flush()
    save_json(OUTPUT/"settled-rates.json",rates)
    marks = np.lib.format.open_memmap(OUTPUT/"mark-oracle.npy",mode="w+",dtype="f8",
                                      shape=(len(SYMBOLS),shape[1]*6,3))
    symbols = {s:i for i,s in enumerate(SYMBOLS)}
    with readonly(OBSERVATIONS) as archive:
        stories,batches = load_news(archive,origin,end)
        sql = """SELECT received_ms,payload FROM observation WHERE source='native_mark_oracle'
                 AND symbol='mainnet' AND received_ms>=? AND received_ms<? ORDER BY received_ms"""
        with gzip.open(OUTPUT/"mark-source.jsonl.gz","wt",encoding="utf-8") as source:
            for received,raw in archive.execute(sql,(origin,mark+MINUTE)):
                row = json.loads(zlib.decompress(raw))
                source.write(json.dumps(dict(received_ms=received,**row),separators=(",",":"))+"\n")
                if received<row["request_ms"] or received-row["request_ms"]>5000:
                    continue
                slot = (received-origin)//10000
                for symbol,price,oracle in row["rows"]:
                    if symbol in symbols and marks[symbols[symbol],slot,0]==0:
                        marks[symbols[symbol],slot]=(received,price,oracle)
    marks.flush()
    with gzip.open(OUTPUT/"news-asof.json.gz","wt",encoding="utf-8") as f:
        json.dump(dict(stories=stories,batch_availability=batches.tolist()),f)
    decisions,features,history,coverage = causal_inputs(asof,origin,begin,end,stories,batches)
    np.savez_compressed(OUTPUT/"decisions.npz",decisions=decisions,features=features,history=history)
    return origin,truth,marks,rates,ForecastInputs(decisions,features,history),coverage


def evaluate(spec):
    begin,end,mark = (ms(spec[k]) for k in ("entry_start","entry_end","valuation"))
    if timestamp()<mark+HOUR:
        raise ValueError("The planned valuation and final feed hour have not matured")
    check_lock(spec)
    if (OUTPUT/"results.json").exists():
        assert load(OUTPUT/"results.json")["lock_sha256"]==file_hash(LOCK)
        return
    origin,truth,observations,rates,inputs,coverage = stage_market(begin,end,mark)
    span = slice(0,len(inputs.data.decisions))
    schedule = Schedule(inputs.data.decisions)
    brackets = fixed_levels(schedule)
    value,exits,scale = load_model("ordered-neural",spec["checkpoint"])
    _,forecasts = predict(inputs,span,value,exits,scale,False,fixed_distances=brackets)
    gate = forecasts[:,1].min(axis=1)>0
    np.savez_compressed(OUTPUT/"forecasts.npz",decisions=schedule.rows, gate=gate, scores=forecasts[:,1])
    vol = volatility(inputs.data,span)
    calibration = load(HERE/"calibration.json")
    probabilities = {m: x["selected"]["rate"] for m,x in calibration["fits"].items()}
    arms = ["gate","constant",*(f"random-{seed}" for seed in calibration["test_seeds"])]
    all_results = {}
    for native in (False,True):
        contract = "sampled_mark" if native else "trade_candle"
        market = ForwardMarket(truth,origin,observations,rates,native,spec)
        results,stats = {},{}
        ledger = OUTPUT/f"{contract}.jsonl.gz"
        partial = ledger.with_suffix(".partial")
        with gzip.open(partial,"wt",encoding="utf-8") as release:
            for arm in arms:
                results[arm]={}
                for mode,_ in MODES:
                    if arm=="gate":
                        admitted = gate
                    elif arm=="constant":
                        admitted = np.ones(len(gate),dtype=bool)
                    else:
                        seed = int(arm.split("-")[1])
                        admitted = np.random.default_rng(seed).random(len(gate))<probabilities[mode]
                    mask = np.zeros((len(gate),2,1),dtype="f4")
                    mask[:,1,0]=admitted
                    book,trades,_ = replay(market,schedule,brackets,mask,vol,mode,begin,mark,
                                           close_book=True,record_plan=False)
                    results[arm][mode]=metrics(market,trades,book,begin,mark)
                    price_audit = [market.path_status(trade) for trade in trades]
                    uncertain = [t["net"] for t,p in zip(trades,price_audit,strict=True) if not p["fully_priced"]]
                    results[arm][mode].update(positive_admissions=int(admitted.sum()),
                                              uncertain_positions=len(uncertain),uncertain_net=sum(uncertain),
                                              fully_priced_fraction=1-len(uncertain)/len(trades) if trades else None)
                    for trade,path in zip(trades,price_audit,strict=True):
                        release.write(json.dumps(dict(trade,arm=arm,mode=mode,**path),allow_nan=False)+"\n")
        partial.replace(ledger)
        for mode,_ in MODES:
            gate_book,constant = (results[name][mode] for name in ("gate","constant"))
            random = [results[name][mode] for name in arms[2:]]
            daily = lambda book: np.asarray(list(book["daily_marked_pnl"].values()))
            exposure = gate_book["marked_gross_usd_hours"]
            random_exposure = float(np.median([b["marked_gross_usd_hours"] for b in random]))
            match = exposure>0 and abs(random_exposure/exposure-1)<=spec["matched_exposure_tolerance"]
            stats[mode] = dict(delta_constant=interval(daily(gate_book),daily(constant)),
                               delta_random_mean=interval(daily(gate_book),np.mean([daily(b) for b in random],axis=0)),
                               random_net_quantiles=np.quantile([b["net"] for b in random],[0,.05,.5,.95,1]).tolist(),
                               random_median_marked_usd_hours=random_exposure,exposure_matched=match,
                               positive_gate_net=gate_book["net"]>0,
                               path_supported=all((b["fully_priced_fraction"] or 0)>=spec["min_priced_position_fraction"]
                                                  for b in (gate_book,constant)),
                               qualified=gate_book["net"]>0 and gate_book["closes"]>=250 and gate_book["win_rate"]>=.95)
        all_results[contract]=dict(books=results,comparisons=stats,ledger_sha256=file_hash(ledger))
        market.asset.cache_clear()
        market.barriers.cache_clear()
        Market.barriers.cache_clear()
    decisions = [m for contract in all_results.values() for m in contract["comparisons"].values()]
    news_complete = coverage["covered_decision_ticks"]/coverage["scheduled_decision_ticks"] >= spec["min_news_covered_decision_fraction"]
    advance = news_complete and all(m["positive_gate_net"] and m["exposure_matched"] and m["path_supported"] and
                  m["delta_constant"]["interval_95_usd"][0]>0 and m["delta_random_mean"]["interval_95_usd"][0]>0
                  for m in decisions)
    save_json(OUTPUT/"results.json",dict(lock_sha256=file_hash(LOCK),window=spec,coverage=coverage,
              decision="advance" if advance else "insufficient_for_advancement", results=all_results,
              news_coverage_supported=news_complete,
              source_sha256={p.name:file_hash(p) for p in OUTPUT.iterdir() if
                             p.suffix in (".npy",".npz") or p.name in ("news-asof.json.gz","settled-rates.json","mark-source.jsonl.gz")}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("freeze","status","evaluate"))
    args = parser.parse_args()
    spec=load(PROTOCOL)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    if args.stage=="freeze":
        freeze(spec)
    elif args.stage=="status":
        health(spec)
    else:
        CACHE.mkdir(exist_ok=True,parents=True)
        with (CACHE/"valuation.lock").open("a") as handle:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            evaluate(spec)


if __name__=="__main__":
    main()
