"""Prepare a disposable point-in-time fixture from the operator's November desk export."""
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

archive, directory = sys.argv[1:]
root = Path(directory)
db = sqlite3.connect(root / "memory.db")
db.execute("CREATE TABLE DeskRecord(id INTEGER PRIMARY KEY,bookId TEXT,key TEXT,shiftId TEXT,kind TEXT,role TEXT,dataJson TEXT,createdAt DATETIME)")
shift_id = "9625cec0-b464-439f-b24d-f6d0e549a8cd"
cutoff = 505947  # First comparison call. Every fact below predates this decision.
focus = ["mainnet:perp:W", "mainnet:perp:BIGTIME", "mainnet:perp:ZRO"]
facts = {key: [] for key in focus}
calls, assets, notes, process_cases = {}, {}, [], []
# Frozen entry records cover two other dates and mechanisms. The outcome ledger is never read here.
quality_ids = {341323, 392655, 505971}
with ZipFile(archive) as z:
    def rows(name):
        with z.open(name + ".jsonl") as stream:
            yield from map(json.loads, stream)
    shift = next(r for r in rows("window/shifts") if r["id"] == shift_id)
    scan = json.loads(shift["briefJson"])["triggers"][0]["payload"]["comparisonBrief"]["candidates"]
    for name in ["context/earlier-decision-history", "window/records"]:
        for row in rows(name):
            if row["bookId"] == shift["bookId"] and row["id"] in quality_ids and row["kind"] == "proposal_revision":
                original = json.loads(row["dataJson"])
                process_cases.append({"sourceId":row["id"], "asOf":row["createdAt"], "thesis":original["thesis"], "legs":original["legs"],
                    "decision":original["decisionPlan"], "economics":original["economics"], "horizon":original["horizon"], "evidenceIds":original["evidenceIds"]})
            if row["bookId"] != shift["bookId"] or row["id"] >= cutoff:
                continue
            data = json.loads(row["dataJson"])
            if row["kind"] in ["proposal_revision", "proposal_review", "note", "candidate_comparison", "research_observation", "research_disposition"]:
                db.execute("INSERT OR IGNORE INTO DeskRecord VALUES(?,?,?,?,?,?,?,?)",
                           (row["id"],row["bookId"],row["key"],row["shiftId"],row["kind"],row["role"],row["dataJson"],
                            int(datetime.fromisoformat(row["createdAt"]).timestamp()*1000)))
            if row["kind"] == "note" and row["role"] == "lead" and row["createdAt"] < shift["createdAt"]:
                notes.append((row["id"], data["summary"]))
            if row["shiftId"] != shift_id:
                continue
            if row["kind"] == "tool":
                calls[data["callId"]] = data["args"]
            elif row["kind"] == "tool_result" and data["name"] in ["market_overview", "market_history", "funding_and_basis", "transaction_cost"]:
                assets[data["artifactId"]] = (data["name"], calls[data["callId"]], row["id"], row["createdAt"])
            elif row["kind"] == "decision_size":
                facts[data["instrumentId"]].append({"sourceId":row["id"], "sizing":data})
    db.commit()
    for a in rows("artifacts"):
        if a["id"] not in assets:
            continue
        name, args, source, at = assets[a["id"]]
        content = a["content"]
        if name == "market_overview":
            for observation in content["observations"]:
                if observation["instrumentId"] in facts:
                    facts[observation["instrumentId"]].append({"sourceId":source,"deliveredAt":at,"observation":observation})
        elif args.get("instrumentId") in facts:
            view = {k:v for k,v in content.items() if k in ["livePriceEvidence","candlesObserved","fundingRate","basisBps","observation"]}
            if name == "transaction_cost":
                view = content
            if name == "market_history":
                view["bars"] = content["candles"][-5:]
            facts[args["instrumentId"]].append({"sourceId":source, "at":at, "observation":view})
db.execute("CREATE INDEX record_kind ON DeskRecord(bookId,kind,id)")
db.close()
packet = {"shiftId":shift_id,"bookId":shift["bookId"],"asOf":max(v[3] for v in assets.values()),
          "notes":sorted(notes, reverse=True)[:3], "assets":[{"instrumentId":i,"screen":next(c for c in scan if c["instrumentId"]==i),"facts":facts[i]} for i in focus]}
# Include the last observed sizing time as well.
packet["asOf"] = max(packet["asOf"],*(row["sizing"]["observedAt"] for r in facts.values() for row in r if "sizing" in row))
packet["processCases"] = list({c['sourceId']:c for c in process_cases}.values())
(root / "facts.json").write_text(json.dumps(packet))
