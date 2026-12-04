"""Conservative source feasibility check for actual historical speech."""
import concurrent.futures
import json
import re
import hashlib
from pathlib import Path
import urllib.request
import urllib.error
import pandas as pd
HERE=Path(__file__).resolve().parent
RT=HERE.parents[1]/".runtime/dsp-v3"
BASE=RT/"program-closeout"
OUT=BASE/"audio-source-html"
OUT.mkdir(exist_ok=True)
CLOCKS=("first_received","recv_at","received_at","received_ms","packet_received_at")
def get(r):
    try:
        req=urllib.request.Request(r.publication_page,headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req,timeout=12) as res:
            blob=res.read()
        d=blob.decode("utf-8",errors="replace")
        (OUT/(r.event_id+".html")).write_bytes(blob)
        media=bool(re.search(r"<video|youtube|startsAt|id=.video|[.]mp4|[.]m3u8",d,re.I))
        transcript=bool(re.search(r"press conference transcript|presconf[^'\"]*[.]pdf",d,re.I))
        page_update=re.search("Last Update:?\\s*(.*?)</",d,re.I)
        return dict(event_id=r.event_id,date=r.utc_date,source=r.publication_page,status="HTTP 200",
                    media_player_or_reference=media,final_transcript_link=transcript,
                    page_update=page_update.group(1).strip() if page_update else None,sha256=hashlib.sha256(blob).hexdigest(),
                    measured_market_receiver_prefix_clock=False,verified_full_publication_clock=False)
    except (OSError,ValueError) as e:
        return dict(event_id=r.event_id,date=r.utc_date,source=r.publication_page,status=str(e),
                    measured_market_receiver_prefix_clock=False,verified_full_publication_clock=False)

def main():
    source=pd.read_csv(RT/"program-20261203/audio-source-candidates.csv")
    source.loc[source.event_id=="fomc-press-20260128","publication_page"]="https://www.federalreserve.gov/monetarypolicy/fomcpressconf20260128.htm"
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        rows=list(pool.map(get,source.itertuples()))
    df=pd.DataFrame(rows)
    df.to_csv(BASE/"audio-feasibility.csv",index=False)
    files=[]
    for p in (RT/"program-20261203",RT/"zip-extension/news",RT/"offline-20261202"):
        files.extend(str(x.relative_to(RT)) for x in p.rglob("*")
                     if x.is_file() and (x.suffix.lower() in (".mp3",".wav",".aac",".vtt",".m4a",".mp4",".srt") or "asr" in x.stem.lower()))
    receipt=dict(candidate_events=len(df),events_before_april=int((df.date<"2026-04-01").sum()),http_200=int(df.status.eq("HTTP 200").sum()),
                 archived_media_indicators=int(df.media_player_or_reference.fillna(False).sum()) if "media_player_or_reference" in df else 0,
                 transcript_indicators=int(df.final_transcript_link.fillna(False).sum()) if "final_transcript_link" in df else 0,
                 accepted_measured_receiver_prefix_clocks=0,accepted_exact_publication_clocks=0,local_media_or_asr_candidates=files)
    (BASE/"audio-summary.json").write_text(json.dumps(receipt,indent=2)+"\n")
    print(receipt)
if __name__=="__main__":
    main()
