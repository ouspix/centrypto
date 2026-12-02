"""Per-leg cash and close-mark diagnostics for non-overlapping frozen five-minute holds."""
import numpy as np
import pandas as pd

from sources import DAY, MIN, STEP, ARMS, series


def value(table, column):
    return table[column].to_numpy(dtype=float)


def max_drawdown(values):
    equity=np.r_[0., values]
    return float(np.max(np.maximum.accumulate(equity)-equity))


def ledger(rows, arm, factor):
    t=rows.copy()
    t["notional"]=t[arm]*factor
    t["position"]=t.notional>0
    t["entered"]=t.position & t.entry.notna()
    t["scored"]=t.entered & t.exit.notna()
    t["unknown_entry"]=t.position & t.entry.isna()
    t["unknown_exit"]=t.entered & t.exit.isna()
    t["quantity"]=(t.notional/t.entry).where(t.entered)
    t["gross"]=(t.side*t.quantity*(t.exit-t.entry)).where(t.scored)
    t["turnover"]=(t.quantity*(t.entry+t.exit)).where(t.scored)
    t["fees"]=.00045*t.turnover
    t["slippage"]=.00025*t.turnover
    # Funding-crossing holds were excluded by the frozen admission rule.
    if len(t) and (((t.origin+MIN)//3_600_000)!=((t.origin+STEP)//3_600_000)).any():
        raise ValueError("Submitted hold crosses a funding boundary")
    t["net"]=t.gross-t.fees-t.slippage
    t["entry_cash"]=-.00070*t.notional.where(t.entered)
    t["exit_cash"]=(t.gross-.00070*t.quantity*t.exit).where(t.scored)
    np.testing.assert_allclose(t.loc[t.scored,"net"],(t.entry_cash+t.exit_cash)[t.scored],rtol=1e-10,atol=1e-8)
    return t


def paths(t):
    # The final proxy is the close of minute four, observed at origin+five minutes.
    # An unobserved entry/exit permanently breaks identification of that portfolio path.
    frames=[]
    for j in range(1,6):
        at=t.origin+j*MIN
        marks=t.entry if j==1 else t["mark"+str(j-1)] if j<5 else t.exit
        live=t.scored & (j<5)
        entered=t.entered & (j<5)
        conditional_cash=t.entry_cash.where(t.scored,0) if j==1 else t.exit_cash.where(t.scored,0) if j==5 else 0
        component_cash=t.entry_cash.where(t.entered,0) if j==1 else t.exit_cash.where(t.scored,0) if j==5 else 0
        entry_turn=t.notional.where(t.entered,0) if j==1 else 0
        exit_turn=(t.exit*t.quantity).where(t.scored,0) if j==5 else 0
        f=pd.DataFrame(dict(time=at,complete_cash_delta=conditional_cash,known_cash_delta=component_cash,
            known_entry_turnover=entry_turn,known_exit_turnover=exit_turn,
            known_realized_gross=t.gross.where(t.scored,0) if j==5 else 0,
            known_fees=(entry_turn+exit_turn)*.00045, known_slippage=(entry_turn+exit_turn)*.00025,
            known_funding=0.,
            unresolved_new=t.unknown_entry.astype(int) if j==1 else t.unknown_exit.astype(int) if j==5 else 0,
            missing_mark=(live & marks.isna()).astype(int),known_position_missing_mark=(entered & marks.isna()).astype(int),
            unrealized=(t.side*t.quantity*(marks-t.entry)).where(live,0),
            known_unrealized=(t.side*t.quantity*(marks-t.entry)).where(entered,0),
            gross_exposure=(t.quantity*marks).where(live,0),net_exposure=(t.side*t.quantity*marks).where(live,0),
            known_gross=(t.quantity*marks).where(entered,0),known_net=(t.side*t.quantity*marks).where(entered,0)))
        frames.append(f)
    # Summation retains other known legs. The missing-mark count masks totals below.
    e=pd.concat(frames).groupby("time",sort=True).sum()
    e["complete_cash"]=e.complete_cash_delta.cumsum()
    e["known_cash_components"]=e.known_cash_delta.cumsum()
    e["unresolved_to_date"]=e.unresolved_new.cumsum()
    e.loc[e.missing_mark>0,["unrealized","gross_exposure","net_exposure"]]=np.nan
    e.loc[e.known_position_missing_mark>0,["known_unrealized","known_gross","known_net"]]=np.nan
    e["complete_mtm"]=e.complete_cash+e.unrealized
    identified=e.unresolved_to_date==0
    e["portfolio_cash"]=e.known_cash_components.where(identified)
    e["portfolio_mtm"]=(e.known_cash_components+e.known_unrealized).where(identified)
    e["portfolio_gross"]=e.known_gross.where(identified)
    e["portfolio_net"]=e.known_net.where(identified)
    return e


def calculate(rows,calendar,arm,factor):
    t=ledger(rows,arm,factor)
    p=paths(t)
    cal=calendar.copy()
    if "mature" not in cal:
        cal["mature"]=cal.scheduled
        cal["future_or_immature"]=0
    days=cal.index
    if len(p):
        p["day"]=series(p.index.to_numpy(dtype=np.int64))
    else:
        p["day"]=pd.Series(dtype=str)
    cols=["notional","scored","entered","unknown_entry","unknown_exit"]
    counts=t.groupby("day")[cols].sum().reindex(days,fill_value=0)
    for k in cols:cal[k]=counts[k]
    cal["no_position_intents"]=(cal.mature>0)&(cal.uncertain_intentions==0)&(cal.notional==0)
    cal["zero_acknowledged_position_intents"]=(cal.mature>0)&(cal.notional==0)
    cal["calendar_window"]=np.select([cal.mature==0,cal.future_or_immature>0],
        ["pending","observed_through_snapshot"],"scheduled_origins_mature")
    cal["unresolved_to_date"]=(cal.unknown_entry+cal.unknown_exit).cumsum()
    cal["uncertain_intentions_to_date"]=cal.uncertain_intentions.cumsum()
    cal["portfolio_identified"]=(cal.unresolved_to_date==0)&((cal.uncertain_intentions_to_date==0)|(arm=="cash"))
    cal["known_cash_flow_components"]=p.groupby("day").known_cash_delta.sum().reindex(days,fill_value=0.)
    cal["complete_cash_flow"]=p.groupby("day").complete_cash_delta.sum().reindex(days,fill_value=0.)
    cal["complete_cash_close"]=cal.complete_cash_flow.cumsum()
    cal["known_cash_components_close"]=cal.known_cash_flow_components.cumsum()
    cal["acknowledged_book_close"]=cal.known_cash_components_close.where(cal.unresolved_to_date==0)
    cal["portfolio_cash_close"]=cal.known_cash_components_close.where(cal.portfolio_identified)
    cal["portfolio_mtm_close"]=cal.portfolio_cash_close
    if len(p) and arm!="cash":
        unknown=calendar.uncertain_intentions.cumsum().reindex(p.day).to_numpy()>0
        p.loc[unknown,["portfolio_mtm","portfolio_cash","portfolio_gross","portfolio_net"]]=np.nan
    for k in ("complete_cash_flow","complete_cash_close","known_cash_flow_components","known_cash_components_close",
              "portfolio_cash_close","portfolio_mtm_close","acknowledged_book_close"):
        cal.loc[cal.mature==0,k]=np.nan
    cal["state"]=np.select([cal.mature==0,~cal.portfolio_identified,cal.no_position_intents,
                            (cal.unknown_entry+cal.unknown_exit)>0],
        ["pending","unknown_portfolio","zero_intentions","unresolved"],"accounted")
    full_dates=cal.mature>0
    scored=t[t.scored]
    unknown_mark=int(p.missing_mark.sum())
    summary=dict(arm=arm,scale=factor,scheduled=int(cal.scheduled.sum()),mature_scheduled=int(cal.mature.sum()),
        submitted=len(t),intended_nonzero=int(t.position.sum()),known_entries=int(t.entered.sum()),
        scored_positions=len(scored),unknown_entries=int(t.unknown_entry.sum()),unknown_exits=int(t.unknown_exit.sum()),
        unresolved_entry_notional=float(t[t.unknown_exit].notional.sum()),unknown_entry_intended_notional=float(t[t.unknown_entry].notional.sum()),
        known_unresolved_entry_cost=float(-t[t.unknown_exit].entry_cash.sum()),
        terminal_carry_status="unknown" if (t.unknown_entry|t.unknown_exit).any() else "flat_for_acknowledged_intentions",
        entered_notional_all=float(t[t.entered].notional.sum()),entry_exposure=float(scored.notional.sum()),
        gross_usd=float(scored.gross.sum()),fees_usd=float(scored.fees.sum()),slippage_usd=float(scored.slippage.sum()),
        funding_usd=0.,net_usd=float(scored.net.sum()),turnover=float(scored.turnover.sum()),
        complete_cash_drawdown=max_drawdown(p.complete_cash),complete_mtm_observed_drawdown=max_drawdown(p.complete_mtm.dropna()),
        complete_mtm_exact_drawdown=np.nan if unknown_mark else max_drawdown(p.complete_mtm),
        missing_position_marks=unknown_mark,
        priced_paths_without_final_policy_label=(int((t.scored&~t.final_policy_label.astype(bool)).sum())
              if "final_policy_label" in t else 0),
        complete_calendar_downside_rms=float(np.sqrt((cal.loc[full_dates,"complete_cash_flow"].clip(upper=0)**2).mean())),
        complete_peak_simultaneous_entry_notional=float(scored.groupby("origin").notional.sum().max()) if len(scored) else 0.,
        complete_peak_observed_gross=float(p.gross_exposure.max()) if len(p) else 0.,
        complete_peak_abs_observed_net=float(p.net_exposure.abs().max()) if len(p) else 0.,
        complete_risk_budget=float((scored.notional*scored.base_q80/10000).sum()),
        excessive_single_intentions=int((t.notional>100.0000001).sum()),
        insufficient_participation=int((t.notional>t.capacity+1e-7).sum()),
        excessive_simultaneous_origins=int((t.groupby("origin").notional.sum()>1400.000001).sum()),
        days_with_mature=int(full_dates.sum()),days_zero_intentions=int(cal.no_position_intents.sum()),
        days_unidentified=int((full_dates & ~cal.portfolio_identified).sum()))
    history_identified=full_dates.any() and cal.loc[full_dates,"portfolio_identified"].all()
    summary["identified_portfolio_cash_drawdown"]=summary["complete_cash_drawdown"] if history_identified else np.nan
    summary["identified_portfolio_mtm_drawdown"]=summary["complete_mtm_exact_drawdown"] if history_identified else np.nan
    return summary,cal,p,t
