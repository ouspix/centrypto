"""Score sealed choices and shared research valuations, including unknown outcomes."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from entry_conditions import condition_at_entry

ARMS = ("original", "assisted", "no_dsp", "blind", "cash")
UNKNOWN = {"missing_entry", "missing_exit", "ambiguous_path", "missing_funding"}


def positive(value):
    return not isinstance(value, bool) and math.isfinite(value) and value > 0


def value(replay, side, qty, limit):
    status = replay["state"]
    if status == "unfilled":
        return 0., 0.
    if status in UNKNOWN:
        return None, None
    if status != "filled":
        raise ValueError(f"Unknown valuation state {status}")
    p, e = replay["entry_price"], replay["exit_price"]
    if not all(map(positive, (p, e))):
        raise ValueError("Invalid execution prices")
    if (side == "buy" and p > limit) or (side == "sell" and p < limit):
        raise ValueError("Modeled entry violates the committed limit")
    fees = [replay["entry_fee_bp"], replay["exit_fee_bp"], replay["additional_cost_usdc"]]
    if not all(math.isfinite(x) and x >= 0 for x in fees):
        raise ValueError("Invalid execution costs")
    cash = qty * (e-p) * (1 if side == "buy" else -1)
    cash -= qty * (p*fees[0] + e*fees[1]) / 10_000 + fees[2]
    funding = replay["settled_funding_cash_usdc"]
    if not math.isfinite(funding):
        raise ValueError("A filled valuation needs settled funding")
    return cash + funding, (cash + funding) * 10_000 / (limit * qty)


def decisions(idea, config):
    original = idea["original"]
    if type(original) is not bool or type(idea.get("packet_ok")) is not bool:
        raise ValueError("Original choice and packet_ok must be booleans")
    assisted = no_dsp = original
    if idea["packet_ok"]:
        assisted, no_dsp = idea.get("assisted"), idea.get("no_dsp")
        if type(assisted) is not bool or type(no_dsp) is not bool:
            raise ValueError("A usable pair requires two committed boolean decisions")
    token = hashlib.sha256(json.dumps([config["blind_salt"],idea["id"]]).encode()).digest()
    uniform = int.from_bytes(token[:8], "big") / 2**64
    return original, assisted, no_dsp, original and uniform < config["blind_take_probability"], False


def blank():
    return dict(known_cash=0., known_bp=0., unresolved=0)


def accumulate(result, cash, bp):
    if cash is None:
        result["unresolved"] += 1
    else:
        result["known_cash"] += cash
        result["known_bp"] += bp


def score(rows, config):
    if not 0 < config["blind_take_probability"] < 1:
        raise ValueError("The fixed blind probability must be between zero and one")
    if not config["blind_salt"]:
        raise ValueError("A registered hash salt is required")
    n = len(rows)
    if not n:
        raise ValueError("No frozen proposal opportunities")
    if len({r["id"] for r in rows}) != n:
        raise ValueError("Duplicate proposal identity")
    result = {}
    detail = []
    for scenario, delay_seconds in (("base", 60), ("delay", 120)):
        arms = {name: dict(**blank(), takes=0, verified_fills=0) for name in ARMS}
        pairs = {name:dict(**blank(), disagreements=0, losses_avoided=0., profits_forgone=0.,
                           added_profit=0., added_loss=0.) for name in ("no_dsp", "original", "blind")}
        for idea in rows:
            qty, limit = idea["quantity"], idea["entry_limit"]
            if not positive(qty) or not positive(limit) or idea["side"] not in ("buy", "sell"):
                raise ValueError("Invalid commitment")
            replay = idea[scenario]
            condition = condition_at_entry(idea, replay, delay_seconds)
            state = replay["state"]
            if state not in UNKNOWN | {"filled", "unfilled"}:
                raise ValueError(f"Unknown valuation state {state}")
            if state == "unfilled" or condition == "failed":
                state, cash, bp = "unfilled", 0., 0.
            elif condition == "unresolved":
                state, cash, bp = "unresolved_entry_condition", None, None
            else:
                cash, bp = value(replay, idea["side"], qty, limit)
            choice = dict(zip(ARMS, decisions(idea, config)))
            row = dict(id=idea["id"], utc_date=idea["utc_date"], scenario=scenario, state=state,
                       source_state=replay["state"], condition=condition,
                       packet_ok=idea["packet_ok"], shared_cash=cash, shared_bp=bp, choices=choice, paired_bp={})
            for arm, take in choice.items():
                arms[arm]["takes"] += take
                arms[arm]["verified_fills"] += bool(take and state == "filled")
                accumulate(arms[arm], cash if take else 0., bp if take else 0.)
            for reference, tally in pairs.items():
                d = int(choice["assisted"]) - int(choice[reference])
                tally["disagreements"] += bool(d)
                row["paired_bp"][reference] = 0. if d == 0 else None if bp is None else d*bp
                if not d:
                    accumulate(tally, 0., 0.)
                elif cash is None:
                    accumulate(tally, None, None)
                else:
                    accumulate(tally, d*cash, d*bp)
                    favorable = "added_profit" if d > 0 else "profits_forgone"
                    adverse = "added_loss" if d > 0 else "losses_avoided"
                    tally[favorable if cash >= 0 else adverse] += abs(cash)
            detail.append(row)
        for tally in list(arms.values()) + list(pairs.values()):
            full = tally["unresolved"] == 0
            tally.update(opportunities=n, known_contribution_bp_per_opportunity=tally["known_bp"]/n,
                         net_bp_per_opportunity=tally["known_bp"]/n if full else None,
                         net_cash_per_opportunity=tally["known_cash"]/n if full else None)
        result[scenario] = dict(policies=arms, assisted_minus=pairs,
                                paired_fallbacks=sum(not r["packet_ok"] for r in rows))
    return result, detail


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tape", required=True, type=Path, help="Frozen, pre-valued JSONL tape")
    cli.add_argument("--registration", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    stats, details = score([json.loads(line) for line in args.tape.read_text().splitlines() if line.strip()],
                           json.loads(args.registration.read_text()))
    (args.out/"summary.json").write_text(json.dumps(stats, indent=2, allow_nan=False)+"\n")
    (args.out/"opportunities.jsonl").write_text("".join(json.dumps(r, allow_nan=False)+"\n" for r in details))
