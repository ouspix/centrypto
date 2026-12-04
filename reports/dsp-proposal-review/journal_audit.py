"""Read-only, outcome-blind inventory of actual proposal revisions."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg

from entry_conditions import text_digest

HERE = Path(__file__).resolve().parent
PANEL = HERE.parents[1] / ".runtime/dsp-v3/zip-extension/panel/panel.json"
START = "2026-11-05"
END = "2026-12-04"
ACTIONS = ("enter", "pass")


def iso(value):
    try:
        when = datetime.fromisoformat(value)
        return when.astimezone(timezone.utc) if when.tzinfo else None
    except (TypeError, ValueError):
        return None


def positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def asset_code(instrument):
    if not isinstance(instrument, str):
        return None
    match = re.fullmatch(r"(?:hyperliquid:)?mainnet:perp:([A-Za-z0-9]+)(?::perp)?", instrument)
    return match[1].casefold() if match else None


def classify(p, decision, roster):
    plan = p.get("decisionPlan") or {}
    action = plan.get("action")
    if p.get("status") == "closed" or action not in ACTIONS:
        return "no_explicit_open_take_or_pass", None
    legs = p.get("legs") or []
    if len(legs) != 1 or asset_code(legs[0].get("instrumentId")) not in roster:
        return "outside_single_contract_risk_roster", None
    leg = legs[0]
    if leg.get("side") not in ("buy", "sell") or not all(positive(leg.get(k)) for k in ("entryPrice", "quantity")):
        return "missing_original_entry_or_quantity", None
    setup = p.get("setup") or {}
    horizon, expiry = setup.get("holdHours"), iso(setup.get("entryExpiresAt"))
    if (not positive(horizon) or not 2 <= horizon <= 48 or horizon != plan.get("horizonHours") or
            not expiry or expiry <= decision or not isinstance(setup.get("strategyVersion"), str)):
        return "missing_original_hold_or_entry_window", None
    entry, stop, target = leg["entryPrice"], setup.get("stopPrice"), setup.get("targetPrice")
    if not positive(stop) or not positive(target):
        return "missing_original_stop_or_target", None
    if not (stop < entry < target if leg["side"] == "buy" else target < entry < stop):
        return "inconsistent_original_levels", None
    if action == "enter" and plan.get("confirmation"):
        return "additional_confirmation_recorded", None
    condition = setup.get("entryCondition")
    if not isinstance(condition, str) or not condition.strip():
        return "missing_original_entry_condition", None
    return "candidate_pending_condition", (setup["strategyVersion"], horizon, action)


def connect(env):
    raw = re.search(r"^DATABASE_URL\s*=\s*(.+)$", env.read_text(), re.M)[1].strip().strip('"\'')
    u = urlsplit(raw)
    if u.scheme not in ("postgresql", "postgres"):
        raise ValueError("This audit expects the PostgreSQL desk journal")
    q = urlencode([(k, v) for k, v in parse_qsl(u.query)
                   if k not in ("schema", "connection_limit", "pool_timeout")])
    return psycopg.connect(urlunsplit(u._replace(query=q)), connect_timeout=7,
                           options="-c default_transaction_read_only=on -c statement_timeout=45000")


def key_for(p, row_key):
    key, shift = p.get("key"), p.get("sourceShiftId")
    if not isinstance(key, str) or not isinstance(shift, str) or not isinstance(p.get("revision"), int):
        return None
    tokens = row_key.removesuffix(f":revision:{p['revision']}").split(":", 3)
    if len(tokens) != 4 or tokens[0] != "proposal" or tokens[2] != "live" or tokens[3] != key:
        return None
    return key


def count_revisions(revisions, comparisons, roster):
    selected, issues, rates, days, ids = {}, Counter(), Counter(), {}, set()
    funnel = Counter()
    for rec in revisions:
        rid, book, row_key, shift, role, created, body = rec
        p = json.loads(body)
        key = key_for(p, row_key)
        if role != "lead" or not key or shift != p.get("sourceShiftId"):
            issues["invalid_live_revision_identity"] += 1
            continue
        urn = (book, key)
        ids.add(urn)
        decision = iso(p.get("updatedAt"))
        stored = created.replace(tzinfo=timezone.utc)
        if not decision or abs((stored - decision).total_seconds()) > 60:
            issues["invalid_commit_clock"] += 1
            continue
        asof = max(stored, decision)
        issue, disposition = classify(p, asof, roster)
        issues[issue] += 1
        if issue != "candidate_pending_condition" or urn in selected:
            continue
        strategy, hours, action = disposition
        rates[strategy, hours, action] += 1
        days.setdefault((strategy, hours, action), set()).add(asof.date().isoformat())
        selected[urn] = (rid, book, shift, p["legs"][0]["instrumentId"], p["legs"][0]["side"],
                         strategy, hours, action, asof.date().isoformat(), p["setup"]["entryCondition"])
    by_shift = {}
    for book, shift, body in comparisons:
        row = json.loads(body)
        if row.get("mode") != "live" or not shift:
            continue
        funnel["live_lead_comparison_records"] += 1
        funnel["explicit_cash_preferred"] += int("preferredInstrumentId" in row and row["preferredInstrumentId"] is None)
        for item in row.get("candidates") or []:
            if item.get("stage") == "investigated":
                sig = (book, shift, item.get("instrumentId"), item.get("entrySide"))
                by_shift.setdefault(sig, []).append(item.get("disposition"))
    for _, book, shift, inst, side, _, _, action, _, _ in selected.values():
        hits = by_shift.get((book, shift, inst, side), [])
        status = ("no_matching_comparison" if not hits else "multiple_matching_comparisons" if len(hits) != 1
                  else "single_comparison_agrees" if hits[0] == action else "single_comparison_disagrees")
        funnel[status] += 1
    return selected, issues, rates, days, funnel, ids


def write_csv(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run(env, out):
    roster = {asset_code(asset) for asset in json.loads(PANEL.read_text())["asset_ids"]} - {None}
    assert len(roster) == 14, roster
    with connect(env) as db:
        with db.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("""SELECT id,"bookId",key,"shiftId",role,"createdAt","dataJson" FROM "DeskRecord"
                           WHERE kind='proposal_revision' AND role='lead' AND key LIKE 'proposal:%%:live:%%'
                             AND "createdAt">=%s AND "createdAt"<%s ORDER BY "createdAt",id""", (START, END))
            revisions = cur.fetchall()
            cur.execute("""SELECT "bookId","shiftId","dataJson" FROM "DeskRecord"
                           WHERE kind='candidate_comparison' AND role='lead'
                             AND "createdAt">=%s AND "createdAt"<%s ORDER BY "createdAt",id""", (START, END))
            comparisons = cur.fetchall()
    out.mkdir(parents=True, exist_ok=True)
    selected, issues, rates, days, funnel, ideas = count_revisions(revisions, comparisons, roster)
    result = []
    for strategy, hours in sorted({(s, h) for s, h, _ in rates}):
        en, pa = ((strategy, hours, a) for a in ACTIONS)
        date_count = len(days.get(en, set()) | days.get(pa, set()))
        result.append(dict(strategy=strategy, hold_hours=hours, distinct_ideas=rates[en]+rates[pa], enters=rates[en],
                           passes=rates[pa], active_utc_dates=date_count))
    result.sort(key=lambda r: (-r["distinct_ideas"], r["hold_hours"], r["strategy"]))
    if result:
        write_csv(out / "journal-cohorts.csv", result)
    with (out / "journal-opportunity-keys.csv").open("w", newline="") as file:
        w = csv.writer(file, lineterminator="\n")
        w.writerow(("idea_sha256", "revision_record_id", "strategy", "hold_hours", "desk_action", "utc_date",
                    "entry_condition", "condition_sha256", "condition_status"))
        for key, (rid, _, _, _, _, strategy, hours, action, day, condition) in sorted(selected.items()):
            w.writerow((hashlib.sha256(json.dumps(key).encode()).hexdigest(),rid,strategy,hours,action,day,
                        condition,text_digest(condition),"unresolved"))
    (out / "journal-feasibility.json").write_text(json.dumps(dict(start_utc=START, end_utc_exclusive=END,
        source="centrypto_app_checkpoint DeskRecord, read-only snapshot, counts only",
        lead_live_revisions=len(revisions), distinct_idea_keys=len(ideas),
        revisions_by_first_exclusion=dict(issues), distinct_candidate_ideas=len(selected),
        verified_entry_conditions=0, unresolved_entry_conditions=len(selected),
        comparison_linkage=dict(funnel), return_outcomes_accessed=False), indent=2)+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--env", type=Path, default=HERE.parents[1] / ".env.local")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    run(args.env, args.out)
