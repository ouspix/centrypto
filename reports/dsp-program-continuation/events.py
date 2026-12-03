"""Finite public-event feasibility audit. Never infer receipt from a VOD timestamp."""
import pandas as pd
from common import HERE,OUT,RT,CUTOFF,DAY,attempt,dump

FED="https://www.federalreserve.gov"
CONFERENCES=["2025-12-10","2026-01-28","2026-03-18","2026-04-29",
             "2026-06-17","2026-07-29","2026-09-16","2026-10-28"]
def run():
    events=pd.read_csv(RT/"zip-extension/news/events.csv")
    events=events.loc[events.event_at<=CUTOFF].copy()
    if events.event_id.duplicated().any():
        raise ValueError("duplicate news event ID")
    earliest=events.groupby("event_id",sort=False).event_at.min()
    delays=events.available_at-events.event_at
    news=dict(records=len(events),identities=int(earliest.size),
              distinct_release_times=int(events.event_at.nunique()),release_days=int((events.event_at//DAY).nunique()),
              before_2026_04_01_release_times=int(events.loc[events.event_at<pd.Timestamp("2026-04-01",tz="UTC").value//10**6].event_at.nunique()),
              model_availability_delay_ms=sorted(delays.unique().tolist()),
              measured_original_receipts=0,local_crypto_fit_support=0)
    rows=[]
    for event in CONFERENCES:
        stamp=event.replace("-","")
        rows.append(dict(event_id="fomc-press-"+stamp,utc_date=event,
            publication_page=f"{FED}/monetarypolicy/fomcpresconf{stamp}.htm",
            final_transcript=f"{FED}/mediacenter/files/FOMCpresconf{stamp}.pdf",
            date_calendar=f"{FED}/monetarypolicy/fomccalendars.htm",
            source_type="post-event archive",receipt_clock="unobserved",
            first_seen_transcript="unobserved",asr_prefix_clock="unobserved",speed_study="blocked"))
    pd.DataFrame(rows).to_csv(OUT/"audio-source-candidates.csv",index=False)
    dump(OUT/"event-feasibility.json",dict(news=news,press_conference_candidates=len(rows),
             initial_fit_press_conferences=3,eligibility="No verified historical incremental audio delivery clocks. No eligible latency study.",
             public_media_only="Recording and transcript existence does not identify viewer delivery or first-seen PDF time."))
if __name__=="__main__":
    with attempt("EVENT_FEASIBILITY"):
        run()
