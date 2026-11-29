"""Forward market adapters for the original allocator and a sampled-mark replay."""

from functools import lru_cache
import json
import zlib

import numpy as np

from sources import SYMBOLS, BAR, HOUR, MINUTE
from run import Market, START
from settings import FEE, MODES
from autonomous_replay import CUTOFF, Passage, minute


class Offset:
    def __init__(self, values, origin):
        self.values,self.origin = values,origin

    def __getitem__(self, key):
        if isinstance(key,slice):
            lo = None if key.start is None else key.start-self.origin
            hi = None if key.stop is None else key.stop-self.origin
            return self.values[slice(lo,hi,key.step)]
        return self.values[key-self.origin]


class MinuteTape:
    def __init__(self, values, origin):
        self.values,self.origin=values,origin

    def __getitem__(self, key):
        asset,tick,*columns = key
        result = Offset(self.values[asset],self.origin)[tick]
        if not columns:
            return result
        return result[...,columns[0]]


def archive_rates(db, symbol, begin, end):
    query = """SELECT event_ms,payload FROM observation WHERE source='hl_settled_rate'
               AND symbol=? AND event_ms>=? AND event_ms<=? ORDER BY event_ms,received_ms"""
    out = {}
    for event,payload in db.execute(query,(symbol,begin,end)):
        out.setdefault(event,float(json.loads(zlib.decompress(payload))["fundingRate"]))
    return out


class ForwardMarket(Market):
    def __init__(self,tape,origin,marks,rates,native,protocol):
        self.origin = minute(origin)
        self.raw = MinuteTape(tape,self.origin)
        self.native,self.marks,self.rates = native,marks,rates
        self.protocol = protocol
        self.stamp = origin

    @lru_cache(maxsize=None)
    def asset(self, asset):
        prices = self.raw.values[asset]
        marks = prices[4::5,3]
        hour0 = (self.stamp-START)//HOUR
        end = self.origin+len(prices)-1
        hourly = np.arange(hour0,end//60+1,dtype="i8")
        amounts = np.zeros(len(hourly))
        missing = np.ones(len(hourly),dtype="i8")
        rates = self.rates.get(asset,{})
        for i,hour in enumerate(hourly):
            at = int(START+hour*HOUR)
            if at not in rates:
                continue
            t = hour*60-self.origin
            if self.native:
                idx = (at-self.stamp)//10000
                observations = self.marks[asset,idx:idx+3]
                ok = np.flatnonzero((observations[:,0]>=at)&(observations[:,0]<=at+1000*self.protocol["oracle_max_delay_seconds"]))
                if not len(ok):
                    continue
                value = observations[ok[0],2]
            else:
                windows = prices[max(0,t-5):t+1,0]
                known = np.flatnonzero(np.isfinite(windows)&(windows>0))
                if not len(known):
                    continue
                value = windows[known[-1]]
            amounts[i] = rates[at]*value
            missing[i] = 0
        return (Offset(marks,self.origin//5), Offset(np.r_[0,amounts.cumsum()],hour0),
                Offset(np.r_[0,missing.cumsum()],hour0))

    @lru_cache(maxsize=None)
    def barriers(self, asset):
        if not self.native:
            return super().barriers(asset)
        native = self.marks[asset,:len(self.raw.values[asset])*6,1].reshape(-1,6)
        high = np.where(native>0,native,-np.inf).max(axis=1)
        low = np.where(native>0,native,np.inf).min(axis=1)
        return Passage(high),Passage(-low)

    def execute(self, asset, sign, decided, through, mode, paid, size, target, stop, probability, close_book):
        if not self.native:
            return super().execute(asset,sign,decided,through,mode,paid,size,target,stop,probability,close_book)
        assert sign==-1 and close_book
        delay, slip = MODES[mode]
        entry = minute(decided)+1+delay
        lo, hi = entry-self.origin,through-self.origin
        up,down = self.barriers(asset)
        first = min(down.first(lo,hi,-target),up.first(lo,hi,stop))
        expected = first+self.origin+1
        trigger_receipt = None
        fallback, stale = False, False
        if first<hi:
            points = self.marks[asset,6*first:6*(first+1),:2]
            hit = np.flatnonzero((points[:,1]>0)&((points[:,1]<=target)|(points[:,1]>=stop)))[0]
            trigger_receipt = int(points[hit,0])
            reason = 1 if points[hit,1]>=stop else 2
            arrival = self.raw[asset,expected:through+1,0]
            valid = np.flatnonzero(np.isfinite(arrival)&(arrival>0))
            if len(valid):
                end = expected+int(valid[0])
                observed,price = end,float(arrival[valid[0]])
                fallback = end>expected
            else:
                fallback = True
        if first==hi or (fallback and not len(valid)):
            end,reason = through,CUTOFF
            closes = self.raw[asset,entry:through,3]
            valid_close = np.flatnonzero(np.isfinite(closes)&(closes>0))
            observed = entry+int(valid_close[-1])+1
            stale = observed<end
            price = float(closes[valid_close[-1]])
        sold,qty = price*(1+slip),size/paid
        trade = dict(asset=asset,symbol=SYMBOLS[asset],sign=sign,decision=decided,entry=entry,
                     end=end,paid=paid,sold=sold,size=size,qty=qty,target=target,stop=stop,
                     probability=probability,reason=reason,price_observed_minute=observed,
                     trigger_receipt_ms=trigger_receipt,late_exit_open=fallback,stale_cutoff=stale)
        funding,missing = self.flows(trade,end-int(end==through))
        fees = FEE*(size+qty*sold)
        trade.update(net=qty*(paid-sold)-fees+funding,funding=funding,fees=fees,missing_funding=missing)
        return trade

    def path_status(self, trade):
        asset,entry,end = (trade[k] for k in ("asset","entry","end"))
        candles = self.raw[asset,entry:end,:4]
        missing_trades = int((~(np.isfinite(candles)&(candles>0)).all(axis=1)).sum())
        max_gap = None
        if self.native:
            lo,hi = (entry-self.origin)*6,(end-self.origin)*6
            times = self.marks[asset,lo:hi,0]
            endpoints = [START+entry*MINUTE,START+end*MINUTE]
            max_gap = int(np.diff(np.r_[endpoints[0],times[times>0],endpoints[1]]).max())
        return dict(missing_trade_minutes=missing_trades,max_mark_gap_ms=max_gap,
                    stale_quote_minutes=end-trade["price_observed_minute"],
                    fully_priced=(not missing_trades and not trade["missing_funding"]
                        and end==trade["price_observed_minute"] and not trade.get("late_exit_open",False)
                        and (max_gap is None or max_gap<=1000*self.protocol["mark_max_gap_seconds"])))
