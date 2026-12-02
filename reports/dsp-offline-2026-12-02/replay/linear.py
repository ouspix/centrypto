"""Offline accounting for a fixed perpetual position. No order placement or side policy."""
from dataclasses import dataclass
import math
HOUR = 3_600_000


@dataclass(frozen=True)
class Settlement:
    event: int
    rate: float
    oracle: float | None


def accepted(capacity, observed_at, decision_cutoff, common_required=100.):
    return (capacity is not None and math.isfinite(capacity) and observed_at is not None
            and observed_at <= decision_cutoff and capacity >= common_required)


def funding(entry_ms, to_ms, signed_units, by_hour):
    """Credit settlements after the entry through and including this valuation event."""
    cash = 0.
    for slot in range(entry_ms//HOUR*HOUR, to_ms+1, HOUR):
        s = by_hour.get(slot)
        if s is None:
            # The frozen archive dates each hourly record within the first second.
            # Missing that record leaves funding unknown if that window could overlap.
            if entry_ms < slot+1000 and to_ms >= slot:
                return None
            continue
        if not slot <= s.event < slot+1000:
            raise ValueError("unexpected settlement time")
        if entry_ms < s.event <= to_ms:
            if not math.isfinite(s.rate):
                return None
            if s.rate == 0:
                continue
            if s.oracle is None or not math.isfinite(s.oracle) or s.oracle <= 0:
                return None
            cash -= signed_units*s.oracle*s.rate
    return cash


def settled_events(rows):
    by_hour = {}
    for row in rows:
        key = row.event//HOUR*HOUR
        if key in by_hour:
            raise ValueError("duplicate funding settlement")
        by_hour[key] = row
    return by_hour


def value(side, entry_notional, entry_price, entry_ms, end_ms, end_price, exit_state,
          settlements, charges_bp=(4.5,2.5)):
    """Value one position at an observed minute close or at its actual exit.

    mark is an open position. timeout/touch are closed positions.
    absent entry, absent exit, ambiguous first touch, or unknown funding remain unpriced.
    """
    if side not in (-1,1) or entry_notional <= 0 or end_ms < entry_ms or any(x<0 for x in charges_bp):
        raise ValueError("invalid linear position")
    if exit_state not in ("mark","touch","timeout","ambiguous","missing_exit","gap"):
        raise ValueError("unknown exit state")
    if entry_price is None or not math.isfinite(entry_price) or entry_price <= 0:
        return dict(state="missing_entry",net=None)
    units = side*entry_notional/entry_price
    entry_charges = [entry_notional*x/10_000 for x in charges_bp]
    settled = None if exit_state in ("gap","ambiguous") else funding(entry_ms,end_ms,units,settlements)
    out = dict(state=exit_state, units=units, entry_fees=entry_charges[0],entry_slippage=entry_charges[1],
               funding=settled,net=None)
    if exit_state in ("ambiguous","missing_exit","gap"):
        return out
    if end_price is None or not math.isfinite(end_price) or end_price <= 0:
        return dict(out,state="missing_mark" if exit_state=="mark" else "missing_exit")
    gross = units*(end_price-entry_price)
    closing = 0 if exit_state=="mark" else abs(units)*end_price
    ef,sl = [closing*x/10_000 for x in charges_bp]
    return dict(out,gross=gross,exit_fees=ef,exit_slippage=sl,
                net=None if settled is None else gross - sum(entry_charges) - ef - sl + settled)
