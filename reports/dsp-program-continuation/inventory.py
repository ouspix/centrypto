"""Produce a field-level vocabulary and link each period to the frozen source families."""
import json
import numpy as np
import pandas as pd
from common import OUT,RT,OLD,HERE,CUTOFF,pq,attempt
from data import BOOK_NAMES,PEER_NAMES

MAIN_SOURCE="corrected 5m inputs"
CONTEXT_SOURCE="normalized context"
PRICE={
 "log_return":("log proportion","log consecutive closes","two contiguous completed 5m candles; both available"),
 "absolute_log_return":("log proportion","absolute log return","same 2 candle dependencies"),
 "log_high_low":("log proportion","log(high/low)","one 5m candle"),
 "log_close_open":("log proportion","log(close/open)","one 5m candle"),
 "close_location":("fraction","(close-low)/(high-low), 0.5 for flat range","one 5m candle"),
 "log_volume":("log native quantity","log1p(volume)","first eligible 5m aggregate"),
 "log_notional":("log USDC proxy","log1p(volume × close)","whole bar, close × volume proxy"),
 "log_volume_change":("log native quantity","differences of consecutive log1p(volume)","two adjacent complete available candles"),
 "executed_trade_imbalance":("fraction","2 × taker buy volume / executed volume – 1","two-sided trade-side aggregates; positive actual volume"),
 "log_trade_count":("log count","log1p(count)","native five-minute bar aggregate if trade count exists"),
 "time_sin":("unitless sine","sin(2π UTC time/86400)","decision time"),
 "time_cos":("unitless cosine","cos(2π UTC time/86400)","decision time"),
}

def spec():
    meta=json.loads((RT/"zip-extension/panel/panel.json").read_text())
    config=json.loads((RT/"five-minute-14/config.json").read_text())
    reg={k["name"]:k for k in config["data"]["feature_registry"]}
    rows=[]
    for name in meta["feature_names"]:
        if name in PRICE:
            unit,transform,aggregation=PRICE[name]
            venue="Hyperliquid recorder/VPS/exchange or native historical candle and fill archives"
            rule="completed-bar clock with retained receipts where known, otherwise bar close"
            if name in ("time_sin","time_cos"):
                venue="UTC grid"
                rule="always known when registered bar eligible"
            physical=MAIN_SOURCE
            age=5
        else:
            d=reg[name]
            unit=d["unit"]
            transform=d.get("transform","identity")
            age=d["max_age_minutes"]
            physical=CONTEXT_SOURCE
            if name in ("open_interest_usd","mark_index_basis_bps","known_funding_rate"):
                venue="Hyperliquid historical contexts/funding and recorder; retained source vintage"
                aggregation="hourly archive or original irregular observation"
                rule=("past settled funding only after assumed +1m archive delay or recorded timestamp"
                      if name=="known_funding_rate" else "archived context +1h or captured as-of clock")
            elif name.startswith("eur"):
                venue="ECB fixing"
                aggregation="daily fixing log change"
                rule="18:00 Europe/Paris on fixing date"
            elif name.startswith("xyz"):
                venue="trade.xyz reference perpetual"
                aggregation="five contiguous archived native-minute bars; separate contract"
                rule="1 minute after five-minute bucket close (assumption)"
            else:
                venue="US listed ETF archive (SPY, GLD, USO)"
                aggregation="session log return"
                rule="07:00 America/New_York following day (assumption)"
        rows.append(dict(field=name,unit=unit,transform=transform,aggregation=aggregation,source=venue,
                         inventory_source=physical,availability_rule=rule,age_cap_minutes=age,
                         event_time="event timestamp retained with normalized observation or bar",
                         mask="archive observed mask; unavailable values zeroed before fit; ages omitted if absent",
                         revisions="frozen corrected vintage; see source-disagreements and context-revisions"))
    for j,k in enumerate(BOOK_NAMES):
        rows.append(dict(field=k,unit=("bp" if j==0 else "fraction" if j in (2,4) else "log native size"),
                         transform=("log1p" if j in (1,3) else "identity"),source="Hyperliquid top-20 archive, Hydromancer Reservoir",
                         inventory_source="top-20 grouped snapshots",aggregation="latest evidenced snapshot",
                         event_time="archive exchange block clock",
                         availability_rule="block time +1 minute (assumption)",
                         age_cap_minutes=10,mask="snapshot exists and is fresh",
                         revisions="frozen archive snapshot revision recorded in original protocol"))
    for j,k in enumerate(PEER_NAMES):
        rows.append(dict(field=k,unit="fraction" if j==2 else "log proportion",transform="identity",
                         source="same Hyperliquid 14-contract panel; leave target out",inventory_source=MAIN_SOURCE,
                         aggregation="same origin mean of 2 or more available peers / fraction seen",
                         event_time="same synchronized decision",
                         availability_rule="use only native panel inputs already available in that bucket",
                         age_cap_minutes=5,mask="at least two contemporaneous peers with returns",
                         revisions="inherits constituent vintages"))
    return pd.DataFrame(rows)

def run():
    f=spec()
    cov=pd.read_parquet(OUT/"instrument-period-field.parquet")
    first_cov=cov.groupby("feature")[["first_available_decision","max_age_minutes"]].agg(
        earliest_usable_ms=("first_available_decision","min"),maximum_observed_age=("max_age_minutes","max")).reset_index()
    support=cov.loc[cov.month<"2026-04"].groupby("feature").available.sum().rename("pre_april_fit_observations")
    table=f.merge(first_cov,left_on="field",right_on="feature",validate="one_to_one").drop(columns="feature")
    table=table.merge(support,left_on="field",right_index=True,validate="one_to_one")
    table.to_csv(HERE/"FIELD_REGISTRY.csv",index=False)
    monthly=cov.merge(f,left_on="feature",right_on="field",validate="many_to_one")
    pq(monthly,OUT/"instrument-period-source-registry.parquet")
    raw=pd.read_csv(OLD/"data/source-inventory.csv")
    raw.loc[raw.instrument_scope.isin(["registered","global","context"])].to_csv(OUT/"physical-source-reference.csv",index=False)

if __name__=="__main__":
    with attempt("FIELD_INVENTORY"):
        run()
