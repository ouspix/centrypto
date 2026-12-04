"""Reprice fixed risk-sizing uses and their cash and minute-close curves."""
import numpy as np
import pandas as pd
from followup_labels import OUT, PREV, BASE, SCENARIOS
from common import MIN, pq
from risk_use import SCENARIOS as COSTS, history, patch_rows, priced, valuation, max_drawdown


def main():
    raw = pd.concat([f for version, _, f, _, _ in history() if version == "v2"], ignore_index=True)
    evidence = pd.read_parquet(BASE.parent / "offline-20261202/economics/outcomes.parquet")
    raw = patch_rows(raw, evidence)
    ledger = pd.read_parquet(PREV / "risk-use-execution.parquet")
    receipt = pd.read_csv(PREV / "risk-use-scenarios.csv").set_index(["scenario","arm"])
    proxy = pd.read_parquet(BASE / "proxy-minutes.parquet").set_index(["coin","minute"])
    assert proxy.index.is_unique
    original = ledger.merge(raw[["origin","coin","mark1","mark2","mark3"]], on=["origin","coin"], validate="many_to_one")
    initial_keys = original.loc[original.unknown_exit, ["origin","coin"]].drop_duplicates()
    assert len(initial_keys) == 1
    days = pd.date_range("2026-06-01","2026-11-30").strftime("%Y-%m-%d")
    compact = []
    curves = []
    dates = []
    for scen, delay, cost, cap in COSTS:
        frame = original[original.scenario.eq(scen)].copy()
        assert (frame.capacity >= cap).all()
        assert (((frame.origin + MIN)//3_600_000) == ((frame.origin + 5*MIN)//3_600_000)).all()
        for tag in SCENARIOS:
            f = frame.copy()
            if tag != "original":
                for field, offset in (("mark3",3),("exit",4)):
                    target = pd.MultiIndex.from_arrays([f.coin,f.origin+offset*MIN],names=["coin","minute"])
                    from_archive = proxy.reindex(target)
                    add = f.unknown_exit.to_numpy() & f[field].isna().to_numpy() & from_archive.close.notna().to_numpy()
                    if tag == "aggregate_checked":
                        add &= from_archive.rejected_by_official_aggregate.eq(False).to_numpy()
                    f.loc[add,field] = from_archive.close.to_numpy()[add]
            if tag != "original":
                control = f[f.arm.eq("constant_matched_to_tree_diagnostic")].copy()
                t = f[f.arm.eq("tree")]
                supported = t.entry.notna() & t.exit.notna()
                control["notional"] = t.loc[supported,"notional"].mean()
                control["arm"] = "constant_matched_to_tree_same_exposure"
                f = pd.concat([f,control],ignore_index=True)
            for arm, g in f.groupby("arm",sort=False):
                t = priced(g,g.notional,cost)
                v = valuation(t,delay)
                ending = t.loc[t.scored]
                v["day"] = pd.to_datetime(v.index,unit="ms",utc=True).strftime("%Y-%m-%d")
                portfolio = v.groupby("day").last().reindex(days)
                unresolved = v.groupby("day").unresolved_new.sum().reindex(days,fill_value=0).cumsum()
                cash = portfolio.known_cash_components.ffill().fillna(0.).where(unresolved.eq(0))
                row = dict(price_scenario=tag,execution_scenario=scen,arm=arm,common_submissions=len(t),
                           priced_count=len(ending),unknown_entries=int(t.unknown_entry.sum()),
                           unknown_exits=int(t.unknown_exit.sum()),days_unidentified=int((unresolved>0).sum()),
                           net=ending.net.sum(),gross=ending.gross.sum(),fees=ending.fee.sum(),
                           slippage=ending.slip.sum(),funding=0.,exposure=ending.notional.sum(),
                           cash_drawdown=max_drawdown(v.complete_cash),minute_close_drawdown=max_drawdown(v.complete_mtm.dropna()))
                if tag == "original":
                    old = receipt.loc[(scen,arm)]
                    for a,b in [("net","net"),("cash_drawdown","cash_drawdown"),("minute_close_drawdown","observed_mtm_drawdown"),
                                ("priced_count","priced_count"),("days_unidentified","days_unidentified")]:
                        np.testing.assert_allclose(row[a],old[b],atol=2e-8,rtol=0)
                compact.append(row)
                curves.append(v.reset_index().assign(price_scenario=tag,execution_scenario=scen,arm=arm))
                dates.append(pd.DataFrame(dict(day=days,portfolio_cash=cash.to_numpy(),unresolved=unresolved.to_numpy(),
                    price_scenario=tag,execution_scenario=scen,arm=arm)))
    pd.DataFrame(compact).to_csv(OUT / "economics.csv", index=False)
    pq(pd.concat(curves,ignore_index=True), OUT / "economics-curves.parquet")
    pd.concat(dates,ignore_index=True).to_csv(OUT / "economics-calendar.csv", index=False)


if __name__ == "__main__":
    main()
