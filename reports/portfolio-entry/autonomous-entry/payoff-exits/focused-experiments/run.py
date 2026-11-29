"""Run frozen ETH post-close and BTC regulatory-news comparisons."""

import argparse
from collections import Counter, deque
import csv
from datetime import date, datetime, time, timedelta
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import train_positive_edge as model
from autonomous_data import STORIES, STORE
from desk_replay import FEE, LIMITS, MIN_NOTIONAL, PARTICIPATION
from publication_news import PublicationWindows, legacy
from settings import DAY, HOUR, MINUTE, START, file_hash, iso, load, ms, save_json
from source_data import GRID
from training_correlations import FRED
from training_future_news_trends import day_resamples, news_onsets, nonoverlapping, sustained_trend, trend_association


END = ms("2026-11-15T00:00:00Z")
CAP = 50.
CLOSED = {"2025-11-27", "2025-12-25", "2026-01-01", "2026-01-19", "2026-02-16",
          "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07"}
EARLY = {"2025-11-28", "2025-12-24"}
ZONE = ZoneInfo("America/New_York")
NDX_FEATURES = ("eth_session", "btc_session", "eth_60m", "btc_60m", "eth_vol_60m", "ndx_session")
BTC_FEATURES = ("prior_trend", "btc_5m", "btc_30m", "btc_60m", "btc_vol_60m", "clock_sin",
                "clock_cos", "eth_60m", "regulatory_onset")


def close_rows(tape, minutes):
    return tape[np.asarray(minutes) - 1, 3]


def returns(tape, start, end):
    prices = close_rows(tape, [start, end])
    return float(np.log(prices[1] / prices[0])) if np.all(np.isfinite(prices) & (prices > 0)) else None


def ndx_cache(path):
    if path.exists():
        return load(path)
    with urlopen(FRED, timeout=30) as source:
        values = re.findall(r"(\d{4}-\d{2}-\d{2})\|([0-9]+(?:\.[0-9]+)?)", source.read().decode())
    available = {k: float(v) for k, v in values if "2025-11-12" <= k <= "2026-11-14"}
    assert "2025-11-12" in available and "2026-11-13" in available
    save_json(path, available)
    return available


def nasdaq(market, begin, end, closes):
    a = model.SYMBOLS.index("ETH")
    eth, btc = market.raw[a], market.raw[model.SYMBOLS.index("BTC")]
    day, previous, rows = date(2025, 11, 12), None, []
    while day <= date(2026, 11, 14):
        key = day.isoformat()
        if day.weekday() < 5 and key not in CLOSED:
            close = ms(datetime.combine(day, time(13 if key in EARLY else 16), ZONE).isoformat())
            at = close + 5 * MINUTE
            if previous and begin <= at < end:
                prev, prev_close = previous
                c, p, t = map(model.minute, (close, prev_close, at))
                aclose = close_rows(eth, np.arange(t-60, t+1, 5))
                vol = np.std(np.diff(np.log(aclose))) if np.all(np.isfinite(aclose) & (aclose > 0)) else None
                ndx = float(np.log(closes[key]/closes[prev])) if key in closes and prev in closes else None
                fields = (returns(eth,p,c), returns(btc,p,c), returns(eth,t-60,t), returns(btc,t-60,t), vol, ndx)
                turnover = float(eth[t-5:t,4].sum()*eth[t-1,3])
                row = dict(day=key, decision_ms=at, cash_close=iso(close), prior_cash_close=iso(prev_close),
                           ndx_current_date=key, ndx_previous_date=prev, ndx_close=closes.get(key),
                           ndx_previous_close=closes.get(prev), ndx_available_asof_verified=False,
                           reference=float(eth[t-1,3]), turnover=turnover, **dict(zip(NDX_FEATURES,fields,strict=True)))
                assert at == close + 5*MINUTE and p < c < t
                rows.append(row)
            previous = key, close
        day += timedelta(days=1)
    return a, NDX_FEATURES, rows, {}


def regulatory(begin, end):
    index = legacy.AssetIndex(model.SYMBOLS)
    records = []
    with gzip.open(STORIES, "rt", encoding="utf-8") as stream:
        for line in stream:
            s = json.loads(line)
            if not s["publication_utc"] or not s["title"]:
                continue
            pub, known = ms(s["publication_utc"]), ms(s["available_utc"])
            if not begin-2*HOUR <= known < end or "BTC" not in s["asset_symbols"]:
                continue
            if "BTC" not in index.match(s["title"]) or not legacy.REGEX["regulatory"].search(
                    s["title"]+" "+(s["description"] or "")):
                continue
            assert pub <= known
            records.append(dict(s, asset_symbols=["BTC"]))
    return records


def btc(market, data, begin, end):
    a = model.SYMBOLS.index("BTC")
    span = data.span(begin, end)
    ids = np.flatnonzero(data.decisions[span]["asset"] == a) + span.start
    rows = data.decisions[ids]
    stamps = rows["at"]
    tape = market.raw[a]
    start, cutoff = map(model.minute, (begin,end))
    origin = max(start - 30, 0)
    part = tape[origin:cutoff]
    absent = np.r_[0, (~(np.isfinite(part[:,:4]) & (part[:,:4]>0)).all(axis=1)).cumsum()]
    minutes = model.minute(stamps)
    col = {name:i for i,name in enumerate(data.manifest["columns"])}
    v240 = data.market[ids,col["volatility_pct_240m"]]/100
    prior_trend = sustained_trend(part,absent,minutes-origin-30,30,v240)
    future_trend = sustained_trend(part,absent,minutes-origin+1,30,v240)
    bat = np.load(STORIES.with_name("batches.npy"))
    loc = np.searchsorted(bat,stamps,side="right")-1
    covered = (loc>=0) & (stamps-bat[np.maximum(loc,0)]<=HOUR)
    stories = regulatory(begin,end)
    flags = PublicationWindows(stories).flags("BTC",stamps)[:,2]
    delayed = [{**s,"available_utc":iso(ms(s["available_utc"])+15*MINUTE)} for s in stories]
    late_flags = PublicationWindows(delayed).flags("BTC",stamps)[:,2]
    onsets = news_onsets(stamps,flags,covered)
    delayed_onsets = news_onsets(stamps,late_flags,covered)
    day_index = stamps // DAY - begin // DAY
    resamples = day_resamples(int(day_index.max())+1)
    trend_stats = {}
    for name,f,o in (("arrival",flags,onsets),("processing_delay_15m",late_flags,delayed_onsets)):
        trend_stats[name] = trend_association(minutes,day_index,prior_trend,future_trend,f,o,covered,30,resamples)
        trend_stats[name]["raw_onsets"] = int(o.sum())
    records = []
    seen_ids = set()
    membership = []
    for s in stories:
        pub, avail = ms(s["publication_utc"]),ms(s["available_utc"])
        stop = min(pub+2*HOUR+1,ms(s["expiry_utc"]))
        if avail < stop:
            membership.append((avail,stop,s))
    for i, (at,t) in enumerate(zip(stamps,minutes,strict=True)):
        x = data.market[ids[i]]
        features = (float(prior_trend[i]),float(x[col["perp_return_pct_5m"]]),returns(tape,t-30,t),
                    float(x[col["perp_return_pct_60m"]]),float(x[col["volatility_pct_60m"]]),
                    float(x[col["clock_sin"]]),float(x[col["clock_cos"]]),
                    float(x[col["eth_return_60m"]]),int(onsets[i]))
        matching = [s for a0,b,s in membership if a0<=at<b] if onsets[i] else []
        if onsets[i]:
            assert matching and all(ms(s["publication_utc"])<=ms(s["available_utc"])<=at for s in matching)
        keys = [s["article_id"] for s in matching]
        repeated = [k for k in keys if k in seen_ids]
        seen_ids.update(keys)
        records.append(dict(day=iso(int(at))[:10],decision_ms=int(at), reference=float(rows[i]["reference"]),
                            turnover=float(rows[i]["turnover"]),news_covered=bool(covered[i]),
                            regulatory_active=int(flags[i]), delayed_onset=int(delayed_onsets[i]),
                            story_ids="|".join(keys), previous_onset_story_ids="|".join(repeated),
                            story_publication="|".join(s["publication_utc"] for s in matching),
                            story_availability="|".join(s["available_utc"] for s in matching),
                            **dict(zip(BTC_FEATURES,features,strict=True))))
    return a,BTC_FEATURES,records,dict(trend=trend_stats, distinct_onset_story_ids=len(seen_ids),
        onset_rows_with_previously_seen_story=sum(bool(t["previous_onset_story_ids"]) for t in records),
        representative_articles=[{k:s[k] for k in ("article_id","title","url","publication_utc","available_utc")}
                                 for s in stories[::max(1,len(stories)//8)][:8]] if end==model.TEACH else [])


def mark_inputs(market,asset,rows,features,horizon,cutoff):
    tape = market.raw[asset]
    _, _, missing = market.asset(asset)
    complete = np.r_[0, (~(np.isfinite(tape[:,:4]) & (tape[:,:4]>0)).all(axis=1)).cumsum()]
    for row in rows:
        at = row["decision_ms"]
        t = model.minute(at)
        scheduled = at + horizon*MINUTE
        exit_minute = model.minute(scheduled + MINUTE - 1)
        row.update(decision_utc=iso(at), scheduled_exit_utc=iso(scheduled),
                   exit_utc=iso(START+exit_minute*MINUTE), exclusion="")
        assert scheduled <= START+exit_minute*MINUTE < scheduled+MINUTE
        row["size"] = min(CAP, LIMITS["maxOrderUsd"], LIMITS["maxInstrumentUsd"],
                          row["turnover"]*PARTICIPATION) if np.isfinite(row["turnover"]) else 0.
        x = np.array([row[k] for k in features],dtype=float)
        end = t+horizon
        if exit_minute >= model.minute(cutoff):
            row["exclusion"]="split_boundary"
        elif not row.get("news_covered",True):
            row["exclusion"]="archive_gap"
        elif row.get("ndx_current_date") and row["ndx_session"] is None:
            row["exclusion"]="ndx_session_missing"
        elif not np.isfinite(x).all() or not (np.isfinite(row["reference"]) and row["reference"]>0):
            row["exclusion"]="input_missing"
        elif row["size"] < MIN_NOTIONAL:
            row["exclusion"]="turnover"
        elif complete[exit_minute+1] != complete[t+1] or not (np.isfinite(tape[end-1,3]) and tape[end-1,3]>0):
            row["exclusion"]="future_path_missing"
        elif any(missing[exit_minute//60+1] != missing[(t+1+delay)//60+1] for _,(delay,_) in model.MODES):
            row["exclusion"]="funding_missing"
        else:
            row["target_log_return"]=float(np.log(tape[end-1,3]/row["reference"]))
    return [r for r in rows if not r["exclusion"]]


def ridge(x,y):
    mu = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale==0] = 1.
    z = (x-mu)/scale
    intercept = y.mean()
    weight = np.linalg.solve(z.T@z + len(x)*.1*np.eye(x.shape[1]), z.T@(y-intercept))
    return dict(mean=mu.tolist(),scale=scale.tolist(),intercept=float(intercept),weight=weight.tolist())


def forecast(x,fit):
    return (x-fit["mean"])/fit["scale"]@fit["weight"] + fit["intercept"]


def replay(market, asset, cohort, predictions, prefix, mode, horizon, begin, end):
    delay, slip = dict(model.MODES)[mode]
    held_until = -1
    pending = deque()
    trades = []
    for row, value in zip(cohort,predictions,strict=True):
        row[prefix+"_forecast_bps"] = float(value*10000)
        row[prefix+"_net"] = 0.
        at = row["decision_ms"]
        t = model.minute(at)
        day = at//DAY
        while pending and pending[0][0]<t-1440:
            pending.popleft()
        cash_today = sum(v for e,v in pending if e<=t and (START+e*MINUTE)//DAY==day)
        available_rolling = sum(v for e,v in pending if e<=t)
        denom = np.exp(value)
        expected = {s:s*(denom*(1-s*slip)/(1+s*slip)-1)
                     - FEE*(1+denom*(1-s*slip)/(1+s*slip)) for s in (-1,1)}
        sign = max(expected,key=expected.get)
        entry, exit_ = t+1+delay, model.minute(at+(horizon+1)*MINUTE-1)
        tape = market.raw[asset]
        paid = float(tape[entry,0]*(1+sign*slip))
        reason = ("edge" if expected[sign]<=0 else "occupied" if held_until>t else
                  "loss_limit" if min(cash_today,available_rolling)<=-LIMITS["maxDailyLossUsd"] else
                  "entry_slippage" if sign*(paid/row["reference"]-1)*10000>LIMITS["maxSlippageBps"] else "filled")
        row[prefix+"_status"] = reason
        if reason!="filled":
            continue
        size = row["size"]
        sold = float(tape[exit_,0]*(1-sign*slip))
        qty = size/paid
        trade = dict(asset=asset, entry=entry, end=exit_, sign=sign, qty=qty, size=size, paid=paid, sold=sold)
        funding, missing = market.flows(trade,exit_)
        assert missing==0 and t<entry<exit_
        fees = FEE*(size+qty*sold)
        net = sign*qty*(sold-paid)-fees+funding
        worst = tape[entry:exit_,2].min() if sign==1 else tape[entry:exit_,1].max()
        mae = max(0.,-sign*(min(worst,tape[exit_,0]) if sign==1 else max(worst,tape[exit_,0]))/paid+sign)
        trade.update(net=net,funding=funding,fees=fees,missing_funding=missing)
        trades.append(trade)
        row.update({prefix+"_"+k:v for k,v in dict(net=net, entry_utc=iso(START+entry*MINUTE), sign=sign,
                   paid=paid,sold=sold,funding=funding,fees=fees,mae_bps=mae*10000).items()})
        held_until=exit_
        pending.append((exit_,net))

    eq = market.valuation(trades,begin,end)[0]
    drawdown = float((np.maximum.accumulate(eq)-eq).max())
    return summarize(cohort,prefix,drawdown)


def summarize(rows, prefix, drawdown=None):
    net = np.array([r.get(prefix+"_net",0.) for r in rows])
    fills = [r for r in rows if r.get(prefix+"_status")=="filled"]
    returns_bps = np.array([r[prefix+"_net"]/r["size"]*10000 for r in fills])
    mae = [r[prefix+"_mae_bps"] for r in fills]
    assert np.isclose(net.sum(),sum(r[prefix+"_net"] for r in fills),atol=1e-10)
    return dict(opportunities=len(rows),executed=len(fills),net_usd=float(net.sum()),
                net_bps_per_opportunity=float(net.mean()/CAP*10000) if len(net) else None,
                net_bps_per_trade=float(returns_bps.mean()) if len(fills) else None,
                wins=int((returns_bps>0).sum()),win_rate=float((returns_bps>0).mean()) if len(fills) else None,
                statuses=dict(Counter(r.get(prefix+"_status","not_in_event_replay") for r in rows)),
                drawdown_usd=drawdown, payoff_quantiles_bps=np.quantile(returns_bps,[0,.1,.5,.9,1]).tolist() if len(fills) else [],
                mae_quantiles_bps=np.quantile(mae,[.5,.9,1]).tolist() if mae else [])


def paired(rows, a,b, block, begin,end, by_day):
    delta = np.array([r[b+"_net"]-r[a+"_net"] for r in rows])
    days = {}
    months = {}
    for r,d in zip(rows,delta,strict=True):
        days[r["day"]] = days.get(r["day"],0.) + d
        k = r["day"][:7]
        m = months.setdefault(k,dict(opportunities=0, baseline_fills=0, addition_fills=0,
                                     baseline_usd=0., addition_usd=0.,delta_usd=0.))
        for field,val in dict(opportunities=1,baseline_fills=r[a+"_status"]=="filled",
                              addition_fills=r[b+"_status"]=="filled",baseline_usd=r[a+"_net"],
                              addition_usd=r[b+"_net"],delta_usd=d).items():
            m[field]+=val
    if by_day:
        keys = [iso(t)[:10] for t in range(begin,end,DAY)]
        counts = Counter(r["day"] for r in rows)
        values = np.array([days.get(k,0.) for k in keys])
        sizes = np.array([counts[k] for k in keys])
    else:
        values,sizes = delta,np.ones(len(delta))
    ci = []
    if len(values):
        rng = np.random.default_rng(8401)
        idx = rng.integers(0,len(values),size=(10000,(len(values)+block-1)//block))
        idx = ((idx[:,:,None]+np.arange(block))%len(values)).reshape(len(idx),-1)[:,:len(values)]
        denom = sizes[idx].sum(axis=1)
        valid = denom>0
        if valid.any():
            ci = np.quantile(values[idx].sum(axis=1)[valid]/denom[valid]/CAP*10000,[.025,.975]).tolist()
    top = sorted(days.items(),key=lambda e:-abs(e[1]))[:5]
    assert np.isclose(sum(m["delta_usd"] for m in months.values()),delta.sum())
    return dict(delta_usd=float(delta.sum()),delta_bps_per_opportunity=float(delta.mean()/CAP*10000) if len(delta) else None,
                interval_95_bps_per_opportunity=ci,monthly=months,influential_dates=top,
                delta_without_most_influential_day=float(delta.sum()-top[0][1]) if top else None)


def write_rows(path, rows):
    columns = list(dict.fromkeys(k for r in rows for k in r))
    with gzip.open(path,"wt",newline="",encoding="utf-8") as f:
        w = csv.DictWriter(f,fieldnames=columns,lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def inputs_manifest(directory, study):
    root = model.prior.HERE.parent.parent
    paths = [GRID, root/"bracket-exits/desk-mandate.json", root/"bracket-exits/desk_replay.py",
             root/"autonomous-entry/autonomous_replay.py", root/"settings.py", root.parent/"three-month-replay/config.py",
             Path(__file__), directory/"protocol.md", HERE/"execution.md"]
    if study=="nasdaq-eth":
        paths.append(directory/"ndx-closes.json")
    else:
        paths.extend((STORE/"decisions.npy",STORE/"market.npy",STORIES,STORIES.with_name("batches.npy")))
        paths.extend((HERE.parent/"training_future_news_trends.py",root/"news-timing/publication_news.py",
                      root.parent/"ridge-news-selection/features.py"))
    coin = "ETH" if study=="nasdaq-eth" else "BTC"
    from settings import WORK, slug
    paths.append(WORK/"assets"/(slug(coin)+".npz"))
    return {p.name:file_hash(p) for p in paths}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("study",choices=("nasdaq-eth","btc-regulatory"))
    parser.add_argument("stage",choices=("fit","evaluate"))
    args = parser.parse_args()
    study, stage = args.study,args.stage
    directory = HERE/study
    is_ndx = study=="nasdaq-eth"
    horizon,block = (60,5) if is_ndx else (30,7)
    begin,end = (model.BEGIN,model.TEACH) if stage=="fit" else (model.TEACH,END)
    market = model.prior.Market()
    if is_ndx:
        data = ndx_cache(directory/"ndx-closes.json")
        asset,features,rows,evidence = nasdaq(market,begin,end,data)
    else:
        asset,features,rows,evidence = btc(market,model.prior.Dataset(),begin,end)
    cohort = mark_inputs(market,asset,rows,features,horizon,end)
    x = np.array([[r[k] for k in features] for r in cohort])
    y = np.array([r["target_log_return"] for r in cohort])
    checkpoint = directory/"fit.json"
    if stage=="fit":
        models = {"A":ridge(x[:,:-1],y),"B":ridge(x,y)}
        manifest = inputs_manifest(directory,study)
        commit = subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=HERE).strip()
        save_json(checkpoint,dict(head=commit, scope=[iso(begin),iso(end)], features=list(features),
                  models=models, sources_sha256=manifest,fit_eligible=len(cohort)))
    else:
        fit = load(checkpoint)
        assert fit["scope"][-1]==iso(begin) and fit["features"]==list(features)
        assert fit["sources_sha256"]==inputs_manifest(directory,study)
        models = fit["models"]
    result = dict(scope=[iso(begin),iso(end)],checkpoint_sha256=file_hash(checkpoint),candidates=len(rows),
                  eligible=len(cohort),exclusions=dict(Counter(r["exclusion"] for r in rows if r["exclusion"])),
                  evidence=evidence, comparisons={})
    for mode,_ in model.MODES:
        a,b = (f"{arm}_{mode}" for arm in ("A","B"))
        pred = [forecast(x[:,:-1],models["A"]),forecast(x,models["B"])]
        result["comparisons"][mode] = {"A":replay(market,asset,cohort,pred[0],a,mode,horizon,begin,end),
                                       "B":replay(market,asset,cohort,pred[1],b,mode,horizon,begin,end),
                                       "paired":paired(cohort,a,b,block,begin,end,not is_ndx)}
        if not is_ndx:
            events = [r for r in cohort if r["regulatory_onset"]]
            ids = nonoverlapping(np.arange(len(events)),np.array([model.minute(r["decision_ms"]) for r in events]),horizon+1)
            subset = [events[i] for i in ids]
            result["comparisons"][mode]["continuous_onsets"] = dict(A=summarize(events,a), B=summarize(events,b),
                paired=paired(events,a,b,block,begin,end,True))
            mat = np.array([[r[k] for k in features] for r in subset])
            ae,be = a+"_events",b+"_events"
            result["comparisons"][mode]["event_only"] = {
                "A":replay(market,asset,subset,forecast(mat[:,:-1],models["A"]),ae,mode,horizon,begin,end),
                "B":replay(market,asset,subset,forecast(mat,models["B"]),be,mode,horizon,begin,end),
                "paired":paired(subset,ae,be,block,begin,end,True)}
    if is_ndx:
        result["evidence"]["raw_ndx_forward_correlation"] = float(np.corrcoef(x[:,-1],y)[0,1])
        result["evidence"]["forecast_rmse_bps"] = {arm:float(np.sqrt(np.mean((forecast(v,models[arm])-y)**2))*10000)
                                                    for arm,v in (("A",x[:,:-1]),("B",x))}
    write_rows(directory/(stage+"-ledger.csv.gz"),rows)
    result["ledger_sha256"]=file_hash(directory/(stage+"-ledger.csv.gz"))
    save_json(directory/(stage+"-results.json"),result)
    print(study,stage,len(cohort),[(m,round(v["paired"]["delta_usd"],4)) for m,v in result["comparisons"].items()])


if __name__=="__main__":
    main()
