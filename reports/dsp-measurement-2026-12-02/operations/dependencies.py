"""Operational receipts only. Makes one public read request and never opens a study for writing."""
import argparse
import json
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen
import pyarrow.parquet as pq
from health import ROOT, OLD, F, W, read, ro, sha, utc, export_csv, stats

UNITS=("continuation.service","risk-v2.service","forward-feed.service","forward-issue.service",
       "continuation-report.service","forward-daily.service","forward-settle.service",
       "continuation-report.timer","forward-issue.timer","forward-daily.timer","forward-settle.timer")
BARS=("instrument_id","timestamp","available_at","open","high","low","close","volume","interval_ms","taker_buy_volume","trade_count")
SIDE=("instrument_id","event_at","available_at","feature","value")


def command(args, timeout=12):
    try:
        p=subprocess.run(args,text=True,capture_output=True,timeout=timeout)
        return dict(code=p.returncode,output=(p.stdout+p.stderr).strip()[-800:])
    except (OSError,subprocess.TimeoutExpired) as exc:
        return {"error":str(exc)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--at",type=int,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(); output=args.output.resolve()
    if any(x.resolve() in (output,*output.parents) for x in (OLD,F,W)):parser.error("Choose a new diagnostic directory")
    s=ro(args.snapshot/"shadow.sqlite3")
    schema, errors, feeds, audit = {},Counter(),[],[]
    for b in s.execute("select origin,meta from batches where status='computed' and completed<=? order by origin",(args.at,)):
        o=b["origin"];cutoff=o+1000; folder=F/"live"/str(o)
        row={"origin":o,"cutoff_ms":cutoff,"summary_published_ms":None,"bars":None,"bars_latest_close_ms":None,
             "bars_latest_available_ms":None,"bars_availability_after_cutoff":None,"bars_availability_at_close":None,
             "side_rows":None,"side_latest_event_ms":None,"side_latest_available_ms":None,"side_available_after_cutoff":None}
        if (path:=F/"feed"/f"{o}.json").exists():
            frame=read(path); row["summary_published_ms"]=frame.get("published")
            if frame.get("end")!=o:errors["feed_end"]+=1
            if row["summary_published_ms"]:feeds.append(row["summary_published_ms"]-o)
        else:errors["missing_feed_summary"]+=1
        for source,expected,clock_name in (("bars",BARS,"timestamp"),("observations",SIDE,"event_at")):
            path=folder/(source+".parquet")
            if not path.exists():errors["missing_"+source]+=1;continue
            parquet=pq.ParquetFile(path)
            schema.setdefault(source,Counter())[str(parquet.schema_arrow)] += 1
            if tuple(parquet.schema_arrow.names)!=expected:errors["unexpected_columns_"+source]+=1;continue
            cols=[clock_name,"available_at"]+(["interval_ms"] if source=="bars" else [])
            table=parquet.read(columns=cols)
            event=table[clock_name].to_numpy(); av=table["available_at"].to_numpy()
            if source=="bars":
                close=event+table["interval_ms"].to_numpy()
                row.update(bars=len(event),bars_latest_close_ms=int(close.max()) if len(event) else None,
                    bars_latest_available_ms=int(av.max()) if len(av) else None,bars_availability_after_cutoff=int((av>cutoff).sum()),
                    bars_availability_at_close=int((av==close).sum()))
                if (av<close).any():errors["availability_before_close"]+=1
            else:
                row.update(side_rows=len(av),side_latest_event_ms=int(event.max()) if len(event) else None,
                     side_latest_available_ms=int(av.max()) if len(av) else None,side_available_after_cutoff=int((av>cutoff).sum()))
                if (av<event).any():errors["availability_before_event"]+=1
        audit.append(row)
    s.close()
    if any(len(x)>1 for x in schema.values()):errors["schema_drift"]+=1
    units={}
    for suffix in UNITS:
        unit="centrypto-dsp-"+suffix
        state=command(["systemctl","--user","show",unit,"-p","MainPID","-p","ActiveState","-p","SubState","-p","Result","-p","NRestarts","-p","ExecMainStartTimestamp","-p","NextElapseUSecRealtime","-p","FragmentPath","-p","DropInPaths"])
        file=next((x.split("=",1)[-1] for x in state.get("output","").splitlines() if x.startswith("FragmentPath=")),None)
        if file and Path(file).is_file():
            state["installed_sha256"]=sha(Path(file))
            registered=next((x for x in (OLD/"units"/unit,F/"units"/unit) if x.is_file()),None)
            state["matches_registered_file"]=registered is not None and sha(registered)==state["installed_sha256"]
        units[unit]=state
    clock_check=time.time_ns()//1000000
    try:
        req=Request("https://api.hyperliquid.xyz/info",data=b'{"type":"meta"}',headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=8) as response:
            meta=json.load(response); network=dict(status=response.status,contracts=len(meta["universe"]))
    except (OSError,ValueError,KeyError) as exc:network={"error":str(exc)}
    feedpaths=list((F/"feed").glob("[0-9]*.json"))
    newest=max(feedpaths,key=lambda f:int(f.stem)) if feedpaths else None
    doc=dict(snapshot_cutoff_utc=utc(args.at),system_probe_started_utc=utc(clock_check),units=units,
        windows_gpu_projection=command(["/usr/lib/wsl/lib/nvidia-smi","--query-gpu=name,driver_version","--format=csv,noheader"]),
        venue_public_info=network,free_storage_bytes=shutil.disk_usage(ROOT).free,registered_python_runtime=read(F/"runtime.json"),
        feed_summary_latest=({k:v for k,v in read(newest).items() if k in ("end","published")} if newest else None),
        retained_schema_frequencies=schema,input_clock_exceptions=errors,observed_files=len(audit)*2,
        producer_summary_publication_ms_after_origin=stats(feeds),
        interpretation="Publication of the aggregate feed file can follow the decision input cutoff. Frozen code filters individual receipts before building it. Native archived bar availability at close is an assumption. Different WSL/venue probes are timestamped separately from database snapshot.")
    output.mkdir(parents=True,exist_ok=True)
    (output/"dependencies.json").write_text(json.dumps(doc,indent=2)+"\n")
    export_csv(output/"input-clocks.csv.gz",audit)
    print("Schema and clock exceptions:",dict(errors),"; host GPU probe:",doc["windows_gpu_projection"].get("code"))


if __name__=="__main__":main()
