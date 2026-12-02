"""Enumerate retained raw observation slots and every interval without a row, before carry-forward."""
import csv

import duckdb
import numpy as np
import pandas as pd

from audit_history import CORE, DAY, MIN, OUT, PANEL, REPORT, RT, STEP, gzip_csv, missing_spans, utc


def main():
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '2GB'})
    timeline = np.load(PANEL / 'times.npy', mmap_mode='r')
    start = int(timeline[0]) - STEP - 1000
    stop = int(timeline[-1]) - 1000
    summary = []
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip_csv(OUT / 'raw-event-gaps.csv.gz') as gaps:
        writer = csv.writer(gaps)
        writer.writerow(['source', 'id', 'feature', 'slot_minutes', 'first_empty_inclusive_ms',
                         'last_empty_exclusive_ms', 'empty_slots'])
        def analyze(source, raw, cadence, interpretation):
            for (ident, feature), series in raw.groupby(['id','feature']):
                width = cadence * MIN
                # Complete UTC intervals only. For close-anchored events a receipt at the
                # final boundary is an endpoint, not part of the preceding time bucket.
                left = ((start + width - 1) // width) * width
                right = (stop // width) * width
                times = series['event_ms'].to_numpy(dtype=np.int64)
                keys = np.unique((times[(times>=left) & (times<right)] - left)//width)
                live = np.zeros((right-left)//width, dtype=bool)
                live[keys] = True
                spans = missing_spans(live)
                for lo, hi in spans:
                    writer.writerow([source, ident, feature, cadence, left + lo*width, left + hi*width, hi-lo])
                summary.append(dict(source=source, permanent_id=ident, feature=feature, slot_minutes=cadence,
                                    complete_slots=len(live), physical_observed_slots=int(live.sum()),
                                    gaps=len(spans), max_empty_slots=max((b-a for a,b in spans),default=0),
                                    first_slot_start_utc=utc(left),exclusive_end_utc=utc(right),
                                    interpretation=interpretation))
        def fetch(query, source):
            return con.execute(query, [str(source)]).df()
        side = fetch('SELECT instrument_id AS id,feature,event_at AS event_ms FROM read_parquet(?)', CORE/'observations.parquet')
        for feature, rows in side.groupby('feature'):
            if feature in ['known_funding_rate','open_interest_usd','mark_index_basis_bps']:
                cadence, interpretation = 60, 'raw arrivals by UTC event hour including irregular recent snapshots'
            elif feature.startswith('xyz_'):
                cadence, interpretation = 5, 'physical proxy close by UTC slot; five contiguous traded minutes required'
            else:
                cadence, interpretation = 1440, 'civil UTC date with release; weekends/holidays and source absences included'
            analyze('corrected normalized observations', rows, cadence, interpretation)
        for name, folder, event_col in [('grouped taker fills','five-minute-14/flow/*.parquet','timestamp'),
                                        ('grouped top-20 snapshots','zip-extension/books/orderbooks*.parquet','t')]:
            data = fetch(f"SELECT 'hyperliquid:mainnet:perp:'||coin AS id,'grouped' AS feature,{event_col} AS event_ms FROM read_parquet(?)", RT/folder)
            analyze(name, data, 5, 'presence of at least one retained raw grouping by UTC event slot')
        native = fetch("SELECT instrument_id AS id, 'OHLCV' AS feature, timestamp AS event_ms FROM read_parquet(?)", CORE/'bars.parquet')
        analyze('corrected native 5m',native,5,'physical 5m opening timestamp; availability may be later')
        endpoints = fetch("SELECT instrument_id AS id, 'close' AS feature, closed_at AS event_ms FROM read_parquet(?)", CORE/'close_endpoints.parquet')
        analyze('five-minute close endpoints',endpoints,5,'physical close event timestamp, final supplied historical vintage')
        news = pd.read_csv(RT/'zip-extension/news/events.csv').rename(columns={'instrument_id':'id', 'event_at':'event_ms'}).assign(feature='release')
        analyze('Fed release archive',news,1440,'UTC date with release; no daily submission schedule')
    con.close()
    pd.DataFrame(summary).to_csv(REPORT/'raw-event-coverage.csv',index=False)
    print(f'{len(summary)} source/instrument/feature combinations checked')


if __name__ == '__main__':
    main()
