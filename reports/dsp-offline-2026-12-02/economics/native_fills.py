"""Read historical HyperCore fills via SQD's bounded public Portal API."""
import gzip
import json
import subprocess
import time
from functools import lru_cache

from capture import CASES, RAW, MIN, digest, now, save


URL="https://portal.sqd.dev/datasets/hyperliquid-fills/stream"
BLOCK_FIELDS={"number":True,"timestamp":True}
FILL_FIELDS={k:True for k in ("time","tid","coin","px","sz","crossed","dir","side")}


def fetch(query):
    for attempt in range(9):
        response=subprocess.run(["curl","--silent","--show-error","--fail-with-body","--max-time","40",
                      "-H","Content-Type: application/json","--data-binary","@-",URL],
                     input=json.dumps(query).encode(),capture_output=True)
        if response.returncode==0 and response.stdout.strip():
            return [json.loads(line) for line in response.stdout.splitlines()]
        if attempt==8:
            raise RuntimeError(f"Portal {query['fromBlock']}..{query['toBlock']}: {response.stdout[:250]} {response.stderr[:200]}")
        time.sleep(min(35,2**attempt))


@lru_cache(maxsize=256)
def header(height):
    q=dict(type="hyperliquidFills",fromBlock=height,toBlock=height+35,includeAllBlocks=True,
           fields=dict(block=BLOCK_FIELDS))
    data=fetch(q)
    if not data:
        raise ValueError(f"No header at {height}")
    return data[0]["header"]


def near_timestamp(target):
    for path in sorted(RAW.glob("sqd-*.json")):
        meta=json.loads(path.read_text())
        if not isinstance(meta,dict) or "first" not in meta:
            continue
        h0,t0=meta["first"]
        h1,t1=meta["last"]
        if abs(target-t0)<3_600_000 and t1>t0:
            return int(h0+(target-t0)*(h1-h0)/(t1-t0))
    if 1787472700000<target<1787473400000 and (RAW/"ironflow-market-clock.csv").exists():
        # Pin independent fill-block anchors for this particular old archive window.
        return 1120479264 if target<1787472900000 else 1120483992
    endpoint=URL.rsplit("/",1)[0]+f"/timestamps/{target//1000}/block"
    answer=subprocess.run(["curl","-fsS","--max-time","20",endpoint],capture_output=True)
    if answer.returncode==0:
        return int(json.loads(answer.stdout)["block_number"])
    # Interpolate verified bracketing block clocks. The final wider bracket guards
    # variation in block time and any pauses in production.
    left=header(1036000998)
    right=header(1238953322)
    assert left["timestamp"]<=target<=right["timestamp"]
    for _ in range(20):
        frac=(target-left["timestamp"])/(right["timestamp"]-left["timestamp"])
        estimate=int(left["number"]+frac*(right["number"]-left["number"]))
        probe=header(estimate)
        delta=probe["timestamp"]-target
        if abs(delta)<2000:
            return probe["number"]
        if delta>0:
            right=probe
        else:
            left=probe
    raise ValueError("Block clock interpolation did not converge")


def capture(job):
    origin,symbols=job
    stem=f"sqd-{origin}"
    output=RAW/f"{stem}.ndjson.gz"
    receipt=RAW/f"{stem}.json"
    if receipt.exists():
        assert digest(output)==json.loads(receipt.read_text())["sha256"]
        return
    start=now()
    sample=RAW/f"{stem}-bounds.json"
    if not sample.exists():
        lo=near_timestamp(origin-10_000)
        hi=near_timestamp(origin+5*MIN+10_000)
        save(sample,[lo,hi])
    lo,hi=json.loads(sample.read_text())
    if hi<=lo:
        # A coarse timestamp index can return reversed approximations. Re-anchor
        # on an observed native header and let the bracketing check refine it.
        center=header(lo)
        lo=center["number"]+int((origin-25_000-center["timestamp"])/70)
        hi=lo+5500
        save(sample,[lo,hi])
    pages=[]
    headers=[]
    cursor=lo
    out=output.with_suffix(".temporary")
    with gzip.open(out,"wt",encoding="utf-8") as file:
        while cursor<=hi:
            query=dict(type="hyperliquidFills",fromBlock=cursor,toBlock=min(hi,cursor+1999),
                       includeAllBlocks=True,fields=dict(block=BLOCK_FIELDS,fill=FILL_FIELDS),fills=[dict(coin=symbols)])
            page=RAW/f"{stem}-page-{cursor}-{query['toBlock']}.json.gz"
            if not page.exists():
                blocks=fetch(query)
                with gzip.open(page,"wt") as page_file:
                    json.dump(blocks,page_file,separators=(",",":"))
            else:
                with gzip.open(page,"rt") as page_file:
                    blocks=json.load(page_file)
            numbers=[b["header"]["number"] for b in blocks]
            assert numbers and all(cursor<=n<=query["toBlock"] for n in numbers) and sorted(set(numbers))==numbers
            for block in blocks:
                file.write(json.dumps(block,separators=(",",":"))+"\n")
                headers.append((block["header"]["number"],block["header"]["timestamp"]))
            pages.append(dict(start=cursor,requested_end=query["toBlock"],first=numbers[0],last=numbers[-1],headers=len(numbers)))
            if numbers[-1]<query["toBlock"] and len(numbers)<2:
                raise ValueError("Portal response did not cover range")
            cursor=numbers[-1]+1
    if headers[0][1]>=origin or headers[-1][1]<origin+5*MIN:
        # Timestamp lookup is approximate in the public index. Expand using the
        # elapsed time this page actually covers and require bracketing evidence.
        ms_per_block=max(10.,(headers[-1][1]-headers[0][1])/max(1,hi-lo))
        if headers[0][1]>=origin:
            lo-=int((headers[0][1]-origin+15_000)/ms_per_block)+100
        if headers[-1][1]<origin+5*MIN:
            hi+=int((origin+5*MIN-headers[-1][1]+15_000)/ms_per_block)+100
        save(sample,[lo,hi])
        return capture(job)
    assert all(a[0]<b[0] and a[1]<=b[1] for a,b in zip(headers,headers[1:]))
    out.replace(output)
    save(receipt,dict(source_url=URL,origin=origin,symbols=symbols,start_ms=start,received_ms=now(),
                      first=headers[0],last=headers[-1],missing_header_heights=hi-lo+1-len(headers),
                      pages=pages,sha256=digest(output)))
    print(origin,symbols,len(headers),flush=True)


if __name__=="__main__":
    jobs=[(int(o),sorted(g.sym)) for o,g in CASES.groupby("origin")]
    jobs.sort(key=lambda job: job[1]==["TRUMP"])
    for job in jobs:
        capture(job)
