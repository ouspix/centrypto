"""Read-only operational audit. All paths are relative to the repository unless absolute."""
import argparse
import csv
import gzip
import hashlib
import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
OLD = ROOT / "reports/dsp-continuation-2026-12-02"
F = ROOT / ".runtime/dsp-v3/forward-60d"
W = ROOT / ".runtime/dsp-v3/continuation-20261202"
NEW = ROOT / ".runtime/dsp-v3/measurement-20261202"
STEP, DAY, GRACE = 300_000, 86_400_000, 3 * 86_400_000


def utc(ms):
    return datetime.fromtimestamp(ms/1000, timezone.utc).isoformat() if ms is not None else None


def read(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def ro(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    return conn


def stats(xs):
    if not xs:
        return {"n": 0}
    xs = sorted(xs)
    return dict(n=len(xs), min=xs[0], median=median(xs), p95=xs[math.ceil(.95*len(xs))-1], max=xs[-1])


def ack_state(origin, at, status, done, ack, deadline, issued):
    if done is None or done > at:
        return "awaiting_deadline" if origin + deadline > at else "overdue_no_record"
    if status != issued:
        return "missed"
    if ack is None or ack > at:
        return "unacknowledged"
    return "on_time" if origin <= done <= ack < origin + deadline else "late_or_clock_invalid"


def gaps(rows, column, bad):
    ranges = []
    for row in rows:
        if row[column] not in bad:
            continue
        o = row["origin"]
        if ranges and ranges[-1]["last"] + STEP == o:
            ranges[-1]["last"] = o
            ranges[-1]["origins"] += 1
        else:
            ranges.append(dict(first=o,last=o,origins=1))
    return ranges


def summary(rows):
    out = {}
    for who in ("shadow", "risk", "parent"):
        counts = Counter(r[who] for r in rows)
        out[who] = dict(counts)
        out[who]["issued"] = sum(counts[s] for s in ("on_time","late_or_clock_invalid","unacknowledged","issued_precommit_only"))
        out[who]["scheduled"] = len(rows)
        for key in ("done_ms","ack_ms"):
            out[who][key + "_after_origin"] = stats([r[who+"_"+key]-r["origin"] for r in rows
                if r.get(who+"_"+key) is not None and r[who] in ("issued_precommit_only","on_time","late_or_clock_invalid","unacknowledged")])
    out["contracts"] = {k:sum(r[k] for r in rows) for k in ("eligible","path","size","due_eligible","due_path","due_size","expired_path","expired_size","pending_path","pending_size","abstained")}
    return out


def audit(at, s, q, p, plan, parent_plan, live, check_inputs=True):
    ids, features = plan["instruments"], plan["features"]
    ttl = {row["name"]:row["max_age_minutes"] for row in read(F/"frozen/five-minute-14/config.json")["data"]["feature_registry"]}
    per_coin = {i:Counter() for i in ids}
    durations = {"last_1h":3600000, "last_6h":21600000, "last_24h":DAY}
    instrument_windows = {win:{coin:Counter() for coin in ids} for win in durations}
    feat = {name:Counter() for name in features}
    violations = Counter()
    hash_counts = Counter()
    original_sha = [(ROOT/f,h) for f,h in plan["hashes"].items()]
    original_sha += [(F/"frozen"/f,h) for f,h in parent_plan["hashes"].items()]
    original_sha += [(F/"software"/f,h) for f,h in parent_plan["software"].items()]
    for path, digest in original_sha:
        if not path.is_file() or sha(path) != digest:
            violations["frozen_hash:"+str(path.relative_to(ROOT))] += 1
    if hashlib.sha256(json.dumps(features).encode()).hexdigest() != plan["feature_schema_sha256"]:
        violations["feature_schema_digest"] += 1
    def keyed(conn, sql):
        return {r["origin"]: r for r in conn.execute(sql,(at,))}
    shadow = keyed(s, "select b.*,a.available from batches b left join availability a using(origin) where b.origin<=?")
    risk = keyed(q, "select i.origin,i.state,i.issued,a.available from intentions i left join acknowledgments a using(origin) where i.origin<=?")
    parent = keyed(p, "select origin,state,seen_ms,input_hashes from batches where origin<=?")
    sch = keyed(s, "select * from schedule where origin<=?")
    risk_sch = keyed(q, "select * from schedule where origin<=?")
    parent_sch = keyed(p, "select * from schedule where origin<=?")
    rows, parent_rows = {}, []
    label_age, retry_age, unresolved_ages = [], [], []
    def parent_row(o):
        b = parent.get(o)
        ready = b and b["seen_ms"]<=at
        state = ("issued_precommit_only" if b["state"]=="issued" else b["state"]) if ready else ("awaiting_deadline" if o+parent_plan["issue_deadline_ms"]>at else "overdue_no_record")
        if state=="issued_precommit_only" and not o<=b["seen_ms"]<o+parent_plan["issue_deadline_ms"]:
            state="late_or_clock_invalid"
        if o not in parent_sch: state = "absent_schedule"
        return dict(origin=o,parent=state,parent_done_ms=b["seen_ms"] if ready else None,parent_ack_ms=None)
    for o in range(parent_plan["runin"], min(at+1,parent_plan["end"]),STEP):
        r=parent_row(o)
        parent_rows.append(dict(**r, phase="study" if o>=parent_plan["start"] else "run-in"))
    for o in range(plan["runin"],min(at+1,plan["end"]),STEP):
        r=parent_row(o)
        r.update(phase="study" if o>=plan["start"] else "run-in")
        for who, dbrow, keys, deadline, issued, calendar in (
            ("shadow",shadow.get(o),("status","completed"),plan["deadline_ms"],"computed",sch),
            ("risk",risk.get(o),("state","issued"),58000,"issued",risk_sch)):
            st,done,ack = (dbrow[keys[0]],dbrow[keys[1]],dbrow["available"]) if dbrow else (None,None,None)
            r[who] = ack_state(o,at,st,done,ack,deadline,issued)
            if o not in calendar or calendar[o]["phase"] != r["phase"]:
                violations[who+"_schedule"]+=1
                r[who]="absent_schedule"
            r[who+"_done_ms"] = done if done is not None and done<=at else None
            r[who+"_ack_ms"] = ack if ack is not None and ack<=at else None
        if r["risk"]=="on_time" and (r["shadow"]!="on_time" or r["risk_done_ms"]<r["shadow_ack_ms"]):
            violations["risk_intention_without_available_forecast"]+=1
        r.update({k:0 for k in ("eligible","size","path","due_eligible","due_path","due_size","expired_path","expired_size","pending_path","pending_size","abstained","forecast_rows")})
        r["cutoff_ms"]=None
        if shadow.get(o) and shadow[o]["status"]=="computed" and shadow[o]["completed"]<=at:
            meta=json.loads(shadow[o]["meta"])
            b=parent.get(o)
            hashes=meta.get("input_hashes",{})
            r["cutoff_ms"]=meta.get("cutoff")
            if meta.get("freeze")!=plan["bundle_digest"] or meta.get("source_clock")!=plan["clock_id"] or meta.get("cutoff")!=o+1000:
                violations["batch_model_schema_clock"]+=1
            if (not b or b["state"]!="issued" or meta.get("parent_issue")!=b["seen_ms"]
                or not (o+1000<=b["seen_ms"]<=shadow[o]["completed"]) or hashes!=json.loads(b["input_hashes"] or "{}")):
                violations["parent_lineage"]+=1
            names={"bars.parquet","observations.parquet","instruments.json","dataset.json"}
            if set(hashes)!=names: violations["input_files_schema"]+=1
            if check_inputs:
                for name in names:
                    path=live/str(o)/name
                    if not path.is_file(): hash_counts["missing"]+=1
                    elif sha(path)!=hashes.get(name): hash_counts["mismatch"]+=1
                    else:hash_counts["verified"]+=1
        rows[o]=r
    lookup = """select f.origin,f.coin,f.payload,l.received path_at,e.received partial_at,
        json_extract(l.payload,'$.path_valid') native_matched, json_array_length(l.payload,'$.minutes') path_length,
        (select count(*) from retries t where t.origin=f.origin and t.coin=f.coin and t.at<=?) retry_count,
        (select max(at) from retries t where t.origin=f.origin and t.coin=f.coin and t.at<=?) last_retry
        from forecasts f left join labels l using(origin,coin)
        left join evidence e on e.origin=f.origin and e.coin=f.coin and e.kind='partial_endpoint'
        where f.origin<=?"""
    for rec in s.execute(lookup,(at,at,at)):
        o,id = rec["origin"],rec["coin"]
        if o not in rows or id not in per_coin:
            violations["unexpected_contract_or_origin"]+=1
            continue
        r=rows[o]
        if r["shadow"] not in {"on_time","late_or_clock_invalid","unacknowledged"}:continue
        r["forecast_rows"]+=1
        item=json.loads(rec["payload"])
        m,ages=item.get("input_mask",[]),item.get("input_age_minutes",[])
        if len(m)!=len(features) or len(ages)!=len(features):violations["mask_age_width"]+=1
        for name,bit,age in zip(features,m,ages):
            f=feat[name]
            f["rows"]+=1
            if bit not in (0,1) or (age is None)!=(not bool(bit)):
                violations["mask_age_disagreement"]+=1
                continue
            if not bit: f["missing"]+=1; continue
            f["observed"]+=1
            if not isinstance(age,(float,int)) or not math.isfinite(age) or age<0:
                violations["invalid_feature_age"]+=1; continue
            f["sum_age_minutes"]+=age
            f["max_age_minutes"]=max(f["max_age_minutes"],age)
            if name in ttl and age>ttl[name]+1e-4:
                f["over_ttl"]+=1
                violations["stale_observed_feature"]+=1
        if r["shadow"]!="on_time":continue
        c=per_coin[id]
        c["issued"]+=1
        reason=item["reason"]
        c["reason_"+reason]+=1
        for name,duration in durations.items():
            if o>at-duration:
                counter=instrument_windows[name][id]
                counter["acknowledged"]+=1
                counter["eligible"]+=int(bool(item["eligible"]))
                counter["reason_"+reason]+=1
        if not item["eligible"]:
            r["abstained"]+=1; c["abstained"]+=1;continue
        c["eligible"]+=1; r["eligible"]+=1
        due=o+STEP; end=due+GRACE
        receipts=[x for x in (rec["path_at"],rec["partial_at"]) if x is not None and x<=at]
        if any(x<due or x>end for x in receipts):violations["settlement_clock"]+=1
        path = rec["path_at"] is not None and due<=rec["path_at"]<=min(at,end)
        if path and (rec["native_matched"]!=1 or rec["path_length"]!=5):
            violations["invalid_stored_path"]+=1
        size = path or any(due<=x<=min(at,end) for x in receipts)
        for target,ok in (("path",path),("size",size)):
            if ok: r[target]+=1;c[target]+=1
            if due<=at:
                if ok:r["due_"+target]+=1
                else:
                    k=("expired_" if at>end else "pending_")+target
                    r[k]+=1;c[k]+=1
                    if target=="path":unresolved_ages.append(at-due)
        if at>=due: r["due_eligible"]+=1;c["due_eligible"]+=1
        if path: label_age.append(rec["path_at"]-due)
        c["retry_attempts"]+=rec["retry_count"]
        if rec["last_retry"] is not None:
            c["retried_contract_origins"]+=1
            if not path:retry_age.append(at-rec["last_retry"])
    for r in rows.values():
        if r["shadow"] in ("on_time","unacknowledged","late_or_clock_invalid") and r["forecast_rows"]!=len(ids):
            violations["incomplete_roster"]+=1
    for name,c in feat.items():
        total=c.pop("sum_age_minutes",0)
        c["mean_observed_age_minutes"]=total/c["observed"] if c["observed"] else None
        c["configured_max_age_minutes"]=ttl.get(name)
    if hash_counts["missing"] or hash_counts["mismatch"]:violations["input_hash"]+=hash_counts["missing"]+hash_counts["mismatch"]
    seq=list(rows.values())
    windows={k:summary([r for r in seq if r["origin"]>at-h]) for k,h in durations.items()}
    windows["all"]=summary(seq)
    for phase in ("study","run-in"):windows[phase]=summary([r for r in seq if r["phase"]==phase])
    def latest(who,states):
        items=[r for r in seq if r[who] in states]
        return items[-1] if items else None
    latest_acked=latest("shadow",{"on_time"})
    alarms=[]
    if violations:alarms.append("integrity_or_clock")
    if any(windows["last_1h"]["shadow"].get(x,0) for x in ("missed","overdue_no_record","unacknowledged","late_or_clock_invalid","absent_schedule")):
        alarms.append("missing_on_time_issue_in_last_hour")
    for who in ("risk","parent"):
        if any(windows["last_1h"][who].get(x,0) for x in ("missed","overdue_no_record","unacknowledged","late_or_clock_invalid","absent_schedule")):
            alarms.append("missing_"+who+"_issue_in_last_hour")
    missing_features=[name for name,c in feat.items() if c["rows"] and not c["observed"]]
    if missing_features:alarms.append("features_absent_across_all_recorded_batches")
    if not latest_acked or (at<plan["end"] and at-latest_acked["origin"]>2*STEP):
        alarms.append("no_recent_on_time_ack")
    if any(x>3600000 for x in unresolved_ages):alarms.append("path_backlog_over_1h")
    if windows["all"]["contracts"]["expired_size"] or windows["all"]["contracts"]["expired_path"]:alarms.append("expired_outcomes")
    latest_avail = {who:latest(who,states) for who,states in (("shadow",{"on_time","late_or_clock_invalid","unacknowledged"}),("risk",{"on_time"}),("parent",{"issued_precommit_only"}))}
    issue_errors=[dict(x) for x in s.execute("select operation,substr(detail,1,100) error_prefix,count(*) n,min(at) first_ms,max(at) last_ms from attempts where at<=? group by 1,2",(at,))]
    return dict(asof_ms=at,asof_utc=utc(at),start_utc=utc(plan["start"]),end_utc=utc(plan["end"]),active_calendar_hours=(at-plan["runin"])/3600000,
        latest_issued=latest_avail, latest_on_time_forecast=latest_acked, windows=windows, last_on_time_ack_utc=utc(latest_acked["shadow_ack_ms"] if latest_acked else None),
        elapsed_parent_calendar=dict(Counter(r["parent"] for r in parent_rows)),
        per_coin=per_coin, per_coin_recent=instrument_windows,features=feat,fully_missing_features=missing_features,frozen_files_checked=len(original_sha),input_hashes=hash_counts, integrity_violations=violations,
        issue_and_settlement_errors=issue_errors, settlement_latency_ms=stats(label_age),
        unclosed_path_age_past_due_ms=stats(unresolved_ages), pending_path_time_since_latest_retry_ms=stats(retry_age),
        missed_runs={who:gaps(seq,who,{"missed","overdue_no_record","unacknowledged","late_or_clock_invalid","absent_schedule"}) for who in ("shadow","risk","parent")},
        alarms=alarms),seq,parent_rows


def export_csv(path, rows):
    if not rows:return
    with gzip.open(path,"wt",newline="") as file:
        writer=csv.DictWriter(file,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,help="Directory with the three backup databases")
    parser.add_argument("--asof-ms",type=int)
    parser.add_argument("--output-dir",type=Path,required=True)
    args=parser.parse_args()
    output=args.output_dir.resolve()
    if any(root.resolve() in (output,*output.parents) for root in (OLD,F,W)):
        parser.error("Choose an output path outside the registered report and runtimes")
    if args.snapshot and args.asof_ms is None:parser.error("--snapshot requires its --asof-ms")
    at=args.asof_ms if args.asof_ms is not None else time.time_ns()//1000000
    s=ro((args.snapshot or W)/"shadow.sqlite3"); q=ro((args.snapshot or W)/"risk-v2.sqlite3"); p=ro((args.snapshot or F)/"ledger.sqlite3")
    result,rows,pr=audit(at,s,q,p,read(OLD/"evidence/commitment.json"),read(F/"protocol.json"),F/"live")
    for d in (s,q,p):d.close()
    output.mkdir(parents=True,exist_ok=True)
    (output/"health.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    export_csv(output/"origins.csv.gz",rows);export_csv(output/"parent-origins.csv.gz",pr)
    print(json.dumps({k:result[k] for k in ("asof_utc","last_on_time_ack_utc","alarms")}))


if __name__=="__main__":
    main()
