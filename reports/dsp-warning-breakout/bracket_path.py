"""Conservative one-minute OHLC sensitivity for a two-sided warning and contingent exit."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT / ".runtime/dsp-v3"
sys.path.insert(0, str(HERE.parent / "dsp-offline-2026-12-02/direction"))
from history import native_receipts, validate_minutes

MIN = 60_000
HOUR = 60 * MIN
CUTOFF = int(pd.Timestamp("2026-12-01T07:40:00Z").timestamp() * 1000)
BAR_COLS = ["open", "high", "low", "close", "volume"]
CANDLE = RT / "continuation-20261202/execution/minutes.parquet"
PATCH = RT / "offline-20261202/economics/minute-corrections.parquet"
FUNDING = RT / "crypto-roster-14/dataset/funding.parquet"


@dataclass
class Bars:
    # OHLCV for outcome validation; separate causal high/low and receipt for triggers.
    outcome: np.ndarray
    low: np.ndarray
    high: np.ndarray
    available_at: np.ndarray


def price_ticket(entry_px, exit_px, side, factor):
    """Fixed 1,000 USDC entry notional; linear P&L with actual filled notionals."""
    if side not in (-1, 1) or not np.isfinite([entry_px, exit_px]).all() or min(entry_px, exit_px) <= 0:
        raise ValueError("invalid ticket")
    result = {}
    for slip_bp, suffix in ((2.5, ""), (5.0, "_stress")):
        slip = slip_bp / 10000
        entry_fill = entry_px * (1 + side * slip)
        exit_fill = exit_px * (1 - side * slip)
        qty = 1000 / entry_fill
        gross = side * qty * (exit_px - entry_px)
        fees = 0.00045 * qty * (entry_fill + exit_fill)
        slippage = qty * slip * (entry_px + exit_px)
        funding = -side * qty * factor
        fields = dict(gross=gross, fees=fees, slippage=slippage, funding=funding,
                      net=gross - fees - slippage + funding, entry_fill=entry_fill,
                      exit_fill=exit_fill, quantity=qty)
        result.update({k + suffix: v for k, v in fields.items()})
    return result


class MinuteBook:
    def __init__(self, start, bars, funding, cutoff=CUTOFF):
        self.start = int(start)
        self.bars = bars
        self.funding = funding
        self.cutoff = int(cutoff)

    def _index(self, symbol, minute):
        if minute % MIN:
            raise ValueError("unaligned minute")
        data = self.bars[symbol.rsplit(":", 1)[-1]]
        index = (int(minute) - self.start) // MIN
        return data, index if 0 <= index < len(data.outcome) else None

    def ohlcv(self, symbol, minute):
        data, i = self._index(symbol, minute)
        if i is None or not np.isfinite(data.outcome[i, 0]):
            return None
        return tuple(data.outcome[i])

    def triggers(self, symbol, minute):
        """A bar can trigger only if its causal vintage arrived before the scheduled fill."""
        data, i = self._index(symbol, minute)
        if i is None or not np.isfinite(data.low[i]) or not (0 < data.available_at[i] < minute + 2 * MIN):
            return None
        return data.low[i], data.high[i]

    def _open(self, symbol, minute):
        row = self.ohlcv(symbol, minute)
        return row[0] if row is not None and row[4] > 0 else np.nan

    def funding_factor(self, symbol, entry_ms, exit_ms):
        symbol = symbol.rsplit(":", 1)[-1]
        entry_ms, exit_ms = int(entry_ms), int(exit_ms)
        if entry_ms > exit_ms:
            raise ValueError("negative holding duration")
        factor = 0.0
        count = 0
        for hour in range(entry_ms // HOUR * HOUR, exit_ms // HOUR * HOUR + 1, HOUR):
            if entry_ms >= hour + MIN - 1 or exit_ms <= hour:
                continue
            record = self.funding.get((symbol, hour))
            if record is None:
                return np.nan, count
            event_ms, rate = record
            if entry_ms < event_ms < exit_ms:
                count += 1
                mark = np.nan
                for lag in range(1, 11):
                    row = self.ohlcv(symbol, hour - lag * MIN)
                    if row is not None and row[4] > 0:
                        mark = row[3]
                        break
                if not np.isfinite(mark) or not np.isfinite(rate):
                    return np.nan, count
                factor += rate * mark
        return factor, count

    def deadline5(self, symbol, entry_ms, entry_px, side):
        """Counterfactual on the identical entry, submitting at minute five with one bar of latency."""
        due = int(entry_ms) + 6 * MIN
        fields = dict(deadline5_status="immature", deadline5_exit_ms=None,
                      deadline5_exit_px=np.nan, deadline5_net=np.nan, deadline5_net_stress=np.nan)
        if due >= self.cutoff:
            return fields
        exit_px = self._open(symbol, due)
        if not np.isfinite(exit_px):
            return dict(fields, deadline5_status="unknown_exit_fill")
        factor, _ = self.funding_factor(symbol, entry_ms, due)
        status = "priced" if np.isfinite(factor) else "unknown_funding"
        result = price_ticket(entry_px, exit_px, side, factor)
        return dict(fields, deadline5_status=status, deadline5_exit_ms=due,
                    deadline5_exit_px=exit_px, deadline5_net=result["net"],
                    deadline5_net_stress=result["net_stress"])

    def replay(self, origin_ms, symbol, ref_price):
        """Price the frozen 15 bp breakout and 40/20 bp take-profit/stop on closed bars."""
        origin = int(origin_ms)
        if origin % MIN:
            raise ValueError("unaligned warning origin")
        result = dict(status="reference_unknown", side=0, trigger_bar_ms=None,
                      entry_ms=None, entry_px=np.nan, exit_trigger_bar_ms=None, exit_ms=None,
                      exit_px=np.nan, reason=None, gross=np.nan, fees=np.nan, slippage=np.nan,
                      funding=np.nan, net=np.nan, net_stress=np.nan, funding_events=None,
                      deadline5_status="no_confirmed_entry", deadline5_exit_ms=None,
                      deadline5_exit_px=np.nan, deadline5_net=np.nan, deadline5_net_stress=np.nan)
        if not np.isfinite(ref_price) or ref_price <= 0:
            return result
        upper = ref_price * (1 + 15 / 10000)
        lower = ref_price * (1 - 15 / 10000)
        for offset in range(1, 5):
            bar = origin + offset * MIN
            if bar + MIN > self.cutoff:
                return dict(result, status="immature")
            observed = self.triggers(symbol, bar)
            if observed is None:
                return dict(result, status="unknown_entry_path")
            low, high = observed
            up, down = high >= upper, low <= lower
            if up and down:
                return dict(result, status="ambiguous_entry", trigger_bar_ms=bar)
            if up or down:
                side = 1 if up else -1
                break
        else:
            return dict(result, status="no_breakout", net=0.0, net_stress=0.0,
                        deadline5_status="no_breakout", deadline5_net=0.0, deadline5_net_stress=0.0)
        entry_ms = bar + 2 * MIN
        result.update(trigger_bar_ms=bar, side=side)
        if entry_ms >= self.cutoff:
            return dict(result, status="immature")
        entry_px = self._open(symbol, entry_ms)
        if not np.isfinite(entry_px):
            return dict(result, status="unknown_entry_fill")
        result.update(entry_ms=entry_ms, entry_px=entry_px)
        result.update(self.deadline5(symbol, entry_ms, entry_px, side))
        target = entry_px * (1 + side * 0.0040)
        stop = entry_px * (1 - side * 0.0020)
        for offset in range(30):
            bar = entry_ms + offset * MIN
            if bar + MIN > self.cutoff:
                return dict(result, status="immature")
            observed = self.triggers(symbol, bar)
            if observed is None:
                return dict(result, status="unknown_exit_path")
            low, high = observed
            profit = high >= target if side > 0 else low <= target
            loss = low <= stop if side > 0 else high >= stop
            if profit and loss:
                return dict(result, status="ambiguous_exit", exit_trigger_bar_ms=bar)
            if profit or loss:
                result.update(exit_trigger_bar_ms=bar, reason="tp" if profit else "sl")
                exit_ms = bar + 2 * MIN
                break
        else:
            result["reason"] = "timeout"
            exit_ms = entry_ms + 31 * MIN
        if exit_ms >= self.cutoff:
            return dict(result, status="immature")
        exit_px = self._open(symbol, exit_ms)
        if not np.isfinite(exit_px):
            return dict(result, status="unknown_exit_fill")
        factor, count = self.funding_factor(symbol, entry_ms, exit_ms)
        result.update(exit_ms=exit_ms, exit_px=exit_px, funding_events=count)
        result.update(price_ticket(entry_px, exit_px, side, factor))
        return dict(result, status="priced" if np.isfinite(factor) else "unknown_funding")


@lru_cache(maxsize=1)
def prepare(earliest_origin_ms, latest_origin_ms):
    """Restore archived causal and outcome vintages on one synchronized minute grid."""
    hashes = json.loads((HERE.parent / "dsp-warning-backtest/evidence/input-hashes.json").read_text())
    for path in (CANDLE, PATCH, FUNDING):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != hashes[str(path.relative_to(ROOT))]:
            raise ValueError(f"source digest mismatch: {path}")
    earliest, latest = int(earliest_origin_ms), int(latest_origin_ms)
    start = earliest // MIN * MIN - 10 * MIN
    end = min(latest // MIN * MIN + 38 * MIN, CUTOFF)
    size = (end - start) // MIN + 1
    columns = ["instrument_id", "timestamp", "available_at", *BAR_COLS]
    symbols = pd.read_csv(HERE.parent / "dsp-movement-joint/evidence/roster.csv").permanent_id
    all_bars = {}
    for symbol in symbols:
        filters = [("instrument_id", "==", symbol), ("timestamp", ">=", start), ("timestamp", "<", end)]
        base = pd.read_parquet(CANDLE, columns=columns, filters=filters)
        native_receipts(base)
        fix = pd.read_parquet(PATCH, columns=columns + ["matched_historical_receipt_ms"], filters=filters)
        fix = fix.copy()
        matched = fix.matched_historical_receipt_ms.notna()
        fix["available_at"] = fix[["available_at", "matched_historical_receipt_ms"]].max(axis=1)
        arrays = Bars(np.full((size, 5), np.nan), np.full(size, np.nan),
                      np.full(size, np.nan), np.zeros(size, dtype="int64"))
        def put(frame, target):
            if frame.empty:
                return
            valid = (validate_minutes(frame) & np.isfinite(frame.volume) & frame.volume.ge(0)
                     & frame.available_at.le(CUTOFF))
            ix = ((frame.timestamp.to_numpy() - start) // MIN).astype(int)
            if target == "outcome":
                arrays.outcome[ix] = frame[BAR_COLS].where(valid, axis="index").to_numpy()
            else:
                use = valid & frame.volume.gt(0)
                arrays.low[ix] = frame.low.where(use).to_numpy()
                arrays.high[ix] = frame.high.where(use).to_numpy()
                arrays.available_at[ix] = frame.available_at.where(use, 0).astype("int64").to_numpy()
        put(base, "outcome")
        put(base, "triggers")
        put(fix, "outcome")
        put(fix[matched], "triggers")
        all_bars[symbol.rsplit(":", 1)[-1]] = arrays
    rates = pd.read_parquet(FUNDING, columns=["instrument_id", "timestamp", "rate"],
                            filters=[("timestamp", ">=", start // HOUR * HOUR), ("timestamp", "<=", end)])
    rates["symbol"] = rates.instrument_id.str.rsplit(":", n=1).str[-1]
    rates["hour"] = rates.timestamp // HOUR * HOUR
    if rates.duplicated(["symbol", "hour"]).any() or rates.timestamp.mod(HOUR).ge(MIN).any():
        raise ValueError("nonunique settlement or unsupported settlement phase")
    by_hour = {(r.symbol, r.hour): (r.timestamp, r.rate) for r in rates.itertuples()}
    return MinuteBook(start, all_bars, by_hour)
