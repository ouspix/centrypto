"""Build the historical clock, causal feature masks and competing first-event outcomes."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
ARCH = ROOT / ".runtime/dsp-v3"
RUN = ARCH / "offline-20261202"
PANEL = ARCH / "zip-extension/panel"
MIN = 60_000
DAY = 1440 * MIN
CUTOFF = int(pd.Timestamp("2026-12-01 07:40:00Z").timestamp()*1000)
CHANNELS = [1, 2, 5, 6, 7, 9, 10, 11, 12]
CLASSES = np.array(["upper", "lower", "neither", "ambiguous", "missing_entry", "gap", "immature", "ineligible"])
EXCLUSIONS = ["eligible", "inactive", "missing_5m", "missing_15m", "insufficient_vol_history"]


def load_panel():
    meta = json.loads((PANEL / "panel.json").read_text())
    panel = {k: np.load(PANEL / (k + ".npy"), mmap_mode="r") for k in ("times", "values", "observed", "ages", "active")}
    panel["coins"] = meta["asset_ids"]
    panel["origin"] = panel["times"] - 1000
    if len(set(panel["coins"])) != 14 or not np.all(np.diff(panel["origin"]) == 5 * MIN) or np.any(panel["origin"] % (5*MIN)):
        raise ValueError("unexpected historical grid")
    return panel


def rolling_sum(values, width):
    cumulative = np.cumsum(values, axis=0, dtype=np.float64)
    result = cumulative.copy()
    result[width:] -= cumulative[:-width]
    return result


def features(p):
    mask = p["observed"][:, :, 0]
    ret = np.where(mask, p["values"][:, :, 0].astype(np.float64)*10_000, 0)
    if not np.all(np.isfinite(ret)):
        raise ValueError("nonfinite observed return")
    three = rolling_sum(mask, 3) == 3
    vol_ok = np.ones_like(mask)
    vol = np.zeros_like(ret)
    for width in (12, 72):
        count = rolling_sum(mask, width)
        vol_ok &= count >= 3
        vol += .5 * rolling_sum(np.abs(ret), width) / np.maximum(count, 1)
    vol = np.clip(vol, 1, 2000)
    reason = np.select([~p["active"], ~mask, ~three, ~vol_ok], [1, 2, 3, 4], default=0).astype("int8")
    return np.stack((ret, rolling_sum(ret, 3)), axis=-1), vol, reason


def validate_minutes(d):
    if d.duplicated(["instrument_id", "timestamp"]).any():
        raise ValueError("duplicate native minute")
    # Original tape rejects conflicts before this reader. Invalid component rows
    # are treated as missing, rather than usable extremes or a zero-price fill.
    valid = (d.timestamp % MIN == 0) & (d.available_at >= d.timestamp + MIN)
    for c in ("open", "high", "low", "close"):
        valid &= np.isfinite(d[c]) & (d[c] > 0)
    valid &= (d.high >= d[["open", "close", "low"]].max(axis=1)) & (d.low <= d[["open", "close"]].min(axis=1))
    return valid.to_numpy()


def native_receipts(base):
    """Restore observed delivery clocks from the exact selected November source/vintage."""
    archive = ARCH/"november-gap"
    gate = pd.read_parquet(archive/"minute-checks.parquet").reset_index()
    clocks = []
    for name in ("vps","recorder"):
        source = pd.read_parquet(archive/"raw"/f"{name}-minutes.parquet")
        if name == "recorder":
            source = source.loc[source.source.isin(["hyperliquid_websocket","hyperliquid_candleSnapshot"])]
        use = gate[name+"_ohlcv"].copy()
        if name == "recorder":
            use &= ~gate.vps_ohlcv
        source = source.sort_values("receipt",na_position="first").drop_duplicates(["symbol","t"],keep="last")
        source["instrument_id"] = "hyperliquid:mainnet:perp:"+source.symbol
        source["window"] = source.t//(5*MIN)*(5*MIN)
        selected = source.merge(gate.loc[use,["instrument_id","timestamp"]].rename(columns={"timestamp":"window"}),
                                on=["instrument_id","window"],validate="many_to_one")
        clocks.append(selected[["instrument_id","t","o","h","l","c","v","receipt"]])
    actual = pd.concat(clocks).rename(columns={"t":"timestamp"})
    recent = base.loc[base.timestamp.between(gate.timestamp.min(),gate.timestamp.max()+4*MIN)].copy()
    recent["row"] = recent.index
    match = recent.merge(actual,on=["instrument_id","timestamp"],validate="one_to_one")
    equal = np.ones(len(match), dtype=bool)
    for c,short in zip(["open","high","low","close","volume"],"ohlcv"):
        equal &= match[c] == match[short]
    match = match.loc[equal & match.receipt.notna()]
    base.loc[match.row, "available_at"] = np.maximum(match.available_at,match.receipt.astype("int64")).to_numpy()
    return dict(exact_native_vintages=len(match), measured_after_close=int((match.receipt>match.timestamp+MIN).sum()),
                higher_than_original_clock=int((match.receipt>match.available_at).sum()))


def minute_arrays(p, correction, destination):
    cols = ["instrument_id", "timestamp", "available_at", "open", "high", "low", "close", "volume"]
    base = pd.read_parquet(ARCH/"continuation-20261202/execution/minutes.parquet", columns=cols,
                           filters=[("instrument_id", "in", p["coins"]), ("timestamp", ">=", int(p["origin"][0])),
                                    ("timestamp", "<", CUTOFF)])
    clock_audit = native_receipts(base)
    if correction is not None:
        addition = pd.read_parquet(correction, columns=cols+["matched_historical_receipt_ms"])
        # Retrieval from a historical block archive is not a contemporary delivery stamp.
        # The sealed historical candle clock applies only to label reconstruction.
        matched = addition.pop("matched_historical_receipt_ms")
        clock_audit.update(corrected_label_minutes=len(addition), matched_contemporary_receipts=int(matched.notna().sum()),
                           corrected_minutes_assumed_at_close=int(matched.isna().sum()))
        addition["available_at"] = np.maximum(addition.timestamp+MIN,matched.fillna(0).astype("int64"))
        expected = pd.read_csv(ROOT/"reports/dsp-measurement-2026-12-02/economics/unresolved.csv")
        keys = {(r.coin, int(r.origin)+offset*MIN) for r in expected.itertuples() for offset in range(5)}
        actual = set(zip(addition.instrument_id,addition.timestamp))
        valid_volume = np.isfinite(addition.volume) & (addition.volume>=0)
        if not actual.issubset(keys) or not valid_volume.all() or not validate_minutes(addition).all():
            raise ValueError("invalid correction")
        base = pd.concat([base, addition], ignore_index=True)
    (destination/"label-clock-audit.json").write_text(json.dumps(clock_audit,indent=2)+"\n")
    mask = validate_minutes(base) & (base.available_at <= CUTOFF)
    base = base.loc[mask]
    t0 = int(p["origin"][0])
    shape = ((int(p["origin"][-1])-t0)//MIN+65, len(p["coins"]))
    a = {c: np.full(shape, np.nan, dtype=np.float64) for c in ("open", "high", "low")}
    a["available_at"] = np.zeros(shape, dtype=np.int64)
    ix = ((base.timestamp.to_numpy()-t0)//MIN, pd.Categorical(base.instrument_id, categories=p["coins"]).codes)
    for c in a:
        a[c][ix] = base[c]
    return t0, a


def target_chunk(a, start, vol):
    # start is the first full minute open after each decision, expressed as
    # row offsets in a regular minute matrix (time x permanent contract).
    entry = a["open"][start]
    width = np.maximum(28, 1.5*np.sqrt(12)*vol)/10_000
    hi, lo = entry*(1+width), entry*(1-width)
    status = np.where(np.isfinite(entry), -1, 4).astype("int8")
    event = np.zeros_like(status)
    gap = np.zeros_like(status)
    count = np.zeros_like(status)
    ready = np.zeros_like(entry, dtype="int64")
    full_ready = ready.copy()
    for j in range(60):
        ix = start+j
        receipt = a["available_at"][ix]
        valid = receipt > 0
        count += valid
        gap[(gap == 0) & ~valid] = j+1
        full_ready = np.maximum(full_ready, receipt)
        pending = status == -1
        status[pending & ~valid] = 5
        observed = pending & valid
        ready[observed] = full_ready[observed]
        up = a["high"][ix] >= hi
        down = a["low"][ix] <= lo
        event[observed & (up | down)] = j+1
        status[observed & up & down] = 3
        status[observed & up & ~down] = 0
        status[observed & ~up & down] = 1
    status[status == -1] = 2
    return dict(raw_outcome=status, entry_proxy=entry, resolution_minute=event,
                first_gap_minute=gap, observed_minutes=count, prefix_ready=ready, full_ready=full_ready)


def build_targets(p, vol, correction, destination):
    t0, a = minute_arrays(p, correction, destination)
    starts = (p["origin"]-t0)//MIN+1
    pieces = {}
    for i in range(0, len(starts), 2400):
        chunk = slice(i, i+2400)
        for k, v in target_chunk(a, starts[chunk], vol[chunk]).items():
            pieces.setdefault(k, []).append(v)
    return {k: np.concatenate(v) for k,v in pieces.items()}


def asof_labels(raw, ready, end, eligible, cutoff):
    status = raw.copy()
    status[(status <= 3) & (ready >= cutoff)] = 5
    status[end >= cutoff] = 6
    status[~eligible] = 7
    return status
