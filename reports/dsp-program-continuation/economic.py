"""Verify the frozen portfolio artifacts and bound the unpriced linear short."""
import json
import numpy as np
import pandas as pd
from common import OUT,OLD,HERE,ROOT,sha,dump,attempt

def short_bound(qty,entry,fee_slip=.0007):
    if not np.isfinite(qty) or not np.isfinite(entry) or qty<=0 or entry<=0 or not 0<=fee_slip<1:
        raise ValueError("invalid admitted short")
    # Settlement excluded in the frozen five-minute policy. With price >= 0,
    # net(q, p) decreases strictly with p. Zero is a supremum, not a quoted fill.
    return qty*entry*(1-fee_slip),qty*(1+fee_slip)

def run():
    old=OLD/"economics"
    manifest=json.loads((old/"manifest.json").read_text())
    for name,digest in manifest["artifacts"].items():
        if sha(ROOT/name)!=digest:raise ValueError(f"value-tape artifact changed: {name}")
    gaps=pd.read_csv(old/"unresolved.csv")
    f=pd.read_csv(old/"before-after.csv")
    f=f[(f.period=="reserve") & (f.scored_positions_after>0)]
    vals=f.merge(gaps,on=["version","period","arm","normalization"],validate="one_to_one")
    outcomes=[]
    for r in vals.itertuples():
        assert r.unknown_entries_after==0 and r.unknown_exits_after==1 and r.side==-1 and np.isnan(r.exit)
        max_unknown,slope=short_bound(r.notional/r.entry,r.entry)
        cap=r.net_usd_after+max_unknown
        outcomes.append(dict(version=r.version,arm=r.arm,normalization=r.normalization,priced_net=r.net_usd_after,
            unresolved_quantity=r.notional/r.entry,known_entry=r.entry,known_entry_cost=r.entry_cash,
            unresolved_exit=r.exit,best_possible_missing_trade_net=max_unknown,max_total_net=cap,
            break_even_exit=(cap/slope if cap>=0 else None),
            conclusion="strictly_negative_for_every_nonnegative_exit" if cap<0 else "profitability_sign_unidentified",
            portfolio_equity_exact=False,days_unidentified=r.days_unidentified_after))
    f=pd.DataFrame(outcomes)
    f.to_csv(OUT/"economic-payoff-bounds.csv",index=False)
    cash=pd.read_csv(old/"risk-comparison.csv")
    cash.to_csv(OUT/"economic-valuation-reference.csv",index=False)
    print(f.query("version=='v2' and arm in ['candidate','constant']").to_string(index=False),flush=True)

if __name__=="__main__":
    with attempt("ECONOMIC_BOUND"):
        run()
