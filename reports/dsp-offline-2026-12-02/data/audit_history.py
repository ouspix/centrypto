"""Audit the immutable corrected panel; run from the checkout root using the DSP Python."""
from contextlib import contextmanager
import csv
import gzip
import json
from io import TextIOWrapper
from pathlib import Path

import numpy as np
import pandas as pd

from freeze_inputs import REPORT, RT

DAY = 86400000
STEP = 300000
MIN = 60000
OUT = RT/'offline-20261202/data'
CORE = RT/'november-gap/boundary/dataset'
PANEL = RT/'zip-extension/panel'


def utc(t):
    return pd.Timestamp(int(t),unit='ms',tz='UTC').isoformat()


@contextmanager
def gzip_csv(path):
    # Stable header and mtime make identical historical bytes reproducible.
    with path.open('wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as compressed:
            with TextIOWrapper(compressed, encoding='utf-8', newline='') as stream:
                yield stream


def missing_spans(mask):
    padded = np.r_[False, ~mask, False]
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return edges.reshape(-1, 2)


def archive_cutoffs(t, ids, masks, maturity):
    stages = json.loads((RT/'five-minute-14/splits.json').read_text())
    indices = np.load(RT/'five-minute-14/indices.npz')
    day0 = t[0]//DAY*DAY
    full = np.arange(day0+1000,t[-1]+1,STEP,dtype='int64')
    pos = np.searchsorted(t,full)
    has = (pos < len(t)) & (t[np.minimum(pos,len(t)-1)]==full)
    label = np.full(len(full),'',object)
    stages_on_grid = np.full(len(full),'',object)
    start = day0
    for stage, spec in stages['partitions'].items():
        mask=(full>=start) & (full<spec['end_ms'])
        label[mask]='selected'
        stages_on_grid[mask]=stage
        label[mask & (full<spec['start_ms'])]='fit_context_warmup' if stage=='train' else 'four_hour_embargo'
        label[mask & (full>=spec['decision_end_ms'])]='predeclared_tail_guard'
        label[mask & ~has]='left_partial_no_prior_bar'
        leftover=(label=='selected') & mask & ~np.isin(full,t[indices[stage]])
        if np.any(leftover):
            if stage not in ('train','tune'): raise ValueError(f'Unexpected evaluation exclusion: {stage}')
            cells=np.flatnonzero(leftover)
            valid=masks[pos[cells]]
            has_label=valid.any(axis=1)
            late=np.where(valid,maturity[pos[cells]],0).max(axis=1)>=spec['end_ms']
            if not np.all(~has_label|late): raise ValueError('Unexplained fitting exclusion')
            label[cells[~has_label]]='no_observed_fit_target'
            label[cells[has_label & late]]='label_availability_purge'
        np.testing.assert_array_equal(full[mask & (label=='selected')],t[indices[stage]])
        start=spec['end_ms']
    assert np.all(label!='')
    records=pd.DataFrame({'decision_ms':full,'stage':stages_on_grid,'reason':label,'date_utc':pd.to_datetime(full,unit='ms',utc=True).date})
    records.groupby(['stage','reason']).size().rename('origins').reset_index().to_csv(REPORT/'legacy-split-counts.csv',index=False)
    records.groupby(['date_utc','stage','reason']).size().rename('origins').reset_index().to_csv(OUT/'legacy-daily-calendar.csv',index=False)
    records['contracts']=len(ids)
    with gzip_csv(OUT/'legacy-origins.csv.gz') as stream:
        records.to_csv(stream,index=False)
    return full


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    spec=json.loads((PANEL/'panel.json').read_text())
    load=lambda name: np.load(PANEL/(name+'.npy'),mmap_mode='r')
    t=load('times')
    ids=spec['asset_ids'];names=spec['feature_names'];modal=spec['modalities']
    active=load('active'); values=load('values'); ob=load('observed'); ages=load('ages')
    masks=load('target_mask')[:,:,0]; yy=load('targets')[:,:,0]; maturity=load('label_end')[:,:,0]
    assert np.all(np.diff(t)==STEP) and np.all(t%STEP==1000)
    full=archive_cutoffs(t,ids,masks,maturity)
    months=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
    monthly_windows={m: np.flatnonzero(months==m) for m in sorted(set(months))}
    path=np.load(RT/'zip-extension/path-risk/outcomes.npz')
    path_ready=path['receipts'][:,:,1]>0
    book=np.load(RT/'zip-extension/books/available.npy',mmap_mode='r')
    news=np.load(RT/'zip-extension/news/available.npy',mmap_mode='r')
    bars=pd.read_parquet(CORE/'bars.parquet',columns=['instrument_id','timestamp','available_at','close'])
    closes=pd.read_parquet(CORE/'close_endpoints.parquet')
    minute_src=RT/'continuation-20261202/execution/minutes.parquet'
    feature_rows=[];monthly=[];assets=[];calendar_cells=[];raw_minute_summary=[]
    gaps_file=OUT/'missing-spans.csv.gz'
    with gzip_csv(gaps_file) as stream:
        writer=csv.writer(stream)
        writer.writerow(['permanent_id','series','first_missing_utc_ms','exclusive_end_utc_ms','missing_grid_points','grid_minutes'])
        for a,symbol in enumerate(ids):
            b=bars[bars.instrument_id==symbol].set_index('timestamp')
            ep=closes[closes.instrument_id==symbol].set_index('closed_at')
            if not b.index.is_unique or not ep.index.is_unique: raise ValueError('Duplicate normalized input key')
            starts=b.reindex(t-1000-STEP)
            ends=ep.reindex(t-1000+STEP)
            bar_exists=np.isfinite(starts.close)
            is_active=(bar_exists & (starts.available_at.to_numpy()<=t)).to_numpy()
            np.testing.assert_array_equal(is_active,active[:,a])
            endpoint_exists=np.isfinite(ends.close).to_numpy()
            np.testing.assert_array_equal(masks[:,a],is_active & endpoint_exists)
            use=masks[:,a]
            np.testing.assert_allclose(yy[use,a],(10000*np.log(ends.close.to_numpy()[use]/starts.close.to_numpy()[use])).astype('float32'),rtol=0,atol=0)
            np.testing.assert_array_equal(maturity[use,a],ends.available_at.to_numpy()[use].astype('int64'))
            first_seen=int(b.index.min()); last_seen=int(b.index.max())
            asset=dict(instrument_id=symbol,first_raw_5m_open_utc=utc(first_seen),last_raw_5m_open_utc=utc(last_seen),
                scheduled_panel=len(t),active=int(is_active.sum()),first_observed_bar_after_window_start=int(sum(t-1000-STEP<first_seen)),
                bars_absent_after_first=int(((t-1000-STEP>=first_seen)&~bar_exists.to_numpy()).sum()),
                bars_exist_too_late=int((bar_exists & ~is_active).sum()),next_close_scored=int(use.sum()),
                eligible_missing_close=int((is_active&~endpoint_exists).sum()),complete_path_active=int((is_active&path_ready[:,a]).sum()))
            assets.append(asset)
            series=[(n,m,ob[:,a,f],ages[:,a,f]) for f,(n,m) in enumerate(zip(names,modal))]
            series += [('active_5m_bar','eligibility',is_active,None),('exact_next_close_return','target',use,None),
                       ('five_minute_path_label','auxiliary_target',path_ready[:,a]&is_active,None),
                       ('top20_book','auxiliary_liquidity',book[:,a].astype(bool),None),
                       ('fed_release_6h','auxiliary_news',news.astype(bool),None)]
            for name,mod,available,age in series:
                mask=np.asarray(available,bool); hits=np.flatnonzero(mask); gaps=missing_spans(mask)
                for lo,hi in gaps:
                    writer.writerow([symbol,name,t[lo],t[hi-1]+STEP,hi-lo,5])
                feature_rows.append(dict(instrument_id=symbol,feature=name,family=mod,scheduled=len(t),
                    observed=len(hits),fraction=len(hits)/len(t),observed_on_active=int((mask&is_active).sum()),
                    fraction_on_active=(mask&is_active).sum()/is_active.sum(),
                    first_decision_utc=utc(t[hits[0]]) if len(hits) else '',last_decision_utc=utc(t[hits[-1]]) if len(hits) else '',
                    gaps=len(gaps),longest_gap_minutes=5*max((hi-lo for lo,hi in gaps),default=0),
                    age_median_minutes=np.median(age[mask]) if age is not None and mask.any() else None,
                    age_p95_minutes=np.quantile(age[mask],.95) if age is not None and mask.any() else None))
                for month,ix in monthly_windows.items():
                    monthly.append(dict(month=month,instrument_id=symbol,series=name,scheduled=len(ix),
                        observed=int(mask[ix].sum()),active=int(is_active[ix].sum()),
                        observed_on_active=int((mask[ix]&is_active[ix]).sum())))
            for month,ix in monthly_windows.items():
                lo=pd.Timestamp(month+'-01',tz='UTC'); upper=int((lo+pd.offsets.MonthBegin()).timestamp()*1000)
                fields=dict(month=month,instrument_id=symbol,full_calendar_origins=lo.days_in_month*288,
                    panel_origins=len(ix),partial_archive_boundary_outside_panel=lo.days_in_month*288-len(ix),
                    before_first_origin_bar=int((t[ix]-1000-STEP<first_seen).sum()),
                    absent_after_first_origin_bar=int(((t[ix]-1000-STEP>=first_seen)&~bar_exists.to_numpy()[ix]).sum()),
                    recorded_but_late=int((bar_exists.to_numpy()[ix]&~is_active[ix]).sum()),
                    active=int(is_active[ix].sum()),active_missing_end=int((is_active[ix]&~endpoint_exists[ix]).sum()),
                    label_matures_on_or_after_month_end=int((use[ix]&(maturity[ix,a]>=upper)).sum()),
                    usable_within_month=int((use[ix]&(maturity[ix,a]<upper)).sum()))
                assert fields['panel_origins']==sum(fields[k] for k in ('before_first_origin_bar','absent_after_first_origin_bar','recorded_but_late','active'))
                assert fields['active']==sum(fields[k] for k in ('active_missing_end','label_matures_on_or_after_month_end','usable_within_month'))
                calendar_cells.append(fields)
            minute=pd.read_parquet(minute_src,columns=['timestamp'],filters=[('instrument_id','=',symbol)]).timestamp.to_numpy()
            first=t[0]-STEP-1000; n=int((t[-1]-1000-first)//MIN)
            pos=(minute-first)//MIN
            valid=(pos>=0)&(pos<n)
            assert np.unique(pos[valid]).size==int(valid.sum())
            present=np.zeros(n,bool);present[pos[valid]]=True
            ranges=missing_spans(present)
            for lo,hi in ranges:
                writer.writerow([symbol,'native_1m_execution_tape',first+lo*MIN,first+hi*MIN,hi-lo,1])
            raw_minute_summary.append(dict(instrument_id=symbol,scheduled=n,observed=int(present.sum()),gaps=len(ranges),
                  longest_gap_minutes=int(max((b-a for a,b in ranges),default=0)),
                  first_observed_utc=utc(minute[valid].min()),last_observed_utc=utc(minute[valid].max())))
    pd.DataFrame(assets).to_csv(REPORT/'instrument-availability.csv',index=False)
    pd.DataFrame(raw_minute_summary).to_csv(REPORT/'minute-availability.csv',index=False)
    pd.DataFrame(feature_rows).to_csv(REPORT/'channel-availability.csv',index=False)
    with gzip_csv(OUT/'monthly-channel-availability.csv.gz') as stream:
        pd.DataFrame(monthly).to_csv(stream,index=False)
    pd.DataFrame(calendar_cells).to_csv(REPORT/'monthly-calendar.csv',index=False)
    print('Panel checks passed for all',len(ids),'instruments and',len(t),'origins',
          'active',int(active.sum()),'signed labels',int(masks.sum()),'complete path/active',int((active&path_ready).sum()))


if __name__=='__main__':
    main()
