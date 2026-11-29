"""Reassemble one archived inference from an export. Reads the zip only."""
import argparse
import json
from zipfile import ZipFile

def read_packet(archive, thread):
    with ZipFile(archive) as z:
        with z.open("window/records.jsonl") as records:
            events = []
            for line in records:
                row = json.loads(line)
                if row["kind"] == "model_packet":
                    event = json.loads(row["dataJson"])
                    if event["threadId"] == thread:
                        events.append({**event, "sourceId": row["id"], "shiftId": row["shiftId"]})
        events.sort(key=lambda event: event["sequence"])
        if not events or events[0]["kind"] != "opening":
            raise ValueError("Opening packet unavailable for this thread")
        if [e["sequence"] for e in events] != list(range(len(events))):
            raise ValueError("Missing archived packet event")
        wanted = {e["artifactId"] for e in events}
        artifacts = {}
        with z.open("artifacts.jsonl") as source:
            for line in source:
                a = json.loads(line)
                if a["id"] in wanted:
                    artifacts[a["id"]] = a
        for e in events:
            a = artifacts.get(e["artifactId"])
            if not a or a["sha256"] != e["sha256"] or a["byteLength"] != e["byteLength"]:
                raise ValueError("Missing or mismatched exported evidence artifact")
            e["payload"] = a["content"]
        return {"thread": thread, "completed": events[-1]["kind"] == "decision",
                "providerCompaction": any(e["kind"] == "compaction" for e in events), "events": events}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("thread")
    args = parser.parse_args()
    print(json.dumps(read_packet(args.archive, args.thread), indent=2, ensure_ascii=False))
