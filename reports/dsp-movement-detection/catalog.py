"""Model-independent native reference and optional minute-close observations."""
import numpy as np
import pandas as pd

from benchmark import OUT, ZIP, MIN, DAY, CUTOFF, capacity, panel_and_labels, index_frame, verified_trades


def episodes(f):
    """Known runs, proved starts and partial-identification block representatives."""
    f = f.sort_values(["asset","origin"]).reset_index(drop=True)
    split = (f.asset.ne(f.asset.shift()) | f.stage.ne(f.stage.shift()) |
             f.origin.diff().ne(5*MIN))
    hit = f.status.eq("hit")
    prev_hit = hit.shift(fill_value=False) & ~split
    start = hit & ~prev_hit
    proved_start = start & (split | f.status.shift().eq("clear"))
    block = (split | f.status.shift().eq("clear")).cumsum()
    first_certain_block = f.index.isin(f[hit].groupby(block[hit],sort=False).head(1).index)
    episode_id = np.where(hit,start.cumsum(),0).astype(np.int32)
    f = f.assign(episode_start=start, proved_episode_start=proved_start,
                 possible_episode_start=~prev_hit & f.status.ne("clear"),
                 certain_event_block=first_certain_block, episode=episode_id)
    starters = f.loc[start,["episode","origin","asset","stage","cross_lo","cross_hi","side","high_vol",
                             "proved_episode_start"]].copy()
    clock = pd.Index(starters.origin.unique())
    grouped = starters.groupby("origin").asset.agg(lambda v: sum(1<<int(i) for i in set(v)))
    peers = grouped.reindex(clock, fill_value=0).to_numpy(int)
    peers |= grouped.reindex(clock+5*MIN,fill_value=0).to_numpy(int)
    peers |= grouped.reindex(clock-5*MIN,fill_value=0).to_numpy(int)
    n = pd.Series({t:int(mask).bit_count() for t,mask in zip(clock,peers)})
    starters["burst_assets"] = starters.origin.map(n)
    starters["episode_end_origin"] = starters.episode.map(f.loc[hit].groupby("episode").origin.max())
    f["burst_assets"] = f.episode.map(starters.set_index("episode").burst_assets).fillna(0).astype("int8")
    return f, starters


def make_stage(p, splits, y, known, source, trades, stage, thresholds):
    t0,x,a = source
    ix=splits[stage]
    info=capacity.CUT[stage]
    end = min(CUTOFF,info["end_ms"])
    mature=p["origin"][ix]+5*MIN<end
    use=p["active"][ix]&mature[:,None]
    f=index_frame(p,ix,use,stage)
    f["hit_minute"]=np.where(known[stage][use],y[ix][use],-1)
    g=capacity.label(f,p,t0,x,a,trades)
    o=g.origin.to_numpy()
    j=g.asset.to_numpy(dtype=int)
    width=np.load(ZIP/"vol.npy",mmap_mode="r")[g.row,j]
    i=(o-t0)//MIN
    bucket=i//5
    past=np.where(g.anchor_path.eq("frozen_previous_bar"),a["close"][bucket-1,j],
                  np.where(g.anchor_path.eq("native_final_minute"),x["close"][i-1,j],np.nan))
    conflict=g[["native_original_conflict","aggregate_conflict","trade_conflict"]].any(axis=1).to_numpy()
    mask=g.first_hit_mask.to_numpy().copy()
    mask[conflict]=63
    possible=(mask[:,None] & (1<<np.arange(5)))!=0
    hit=(mask & 32)==0
    clear=(mask & 31)==0
    status=np.select([hit,clear],["hit","clear"],default="unknown")
    lo=np.where(possible.any(1),o+possible.argmax(1)*MIN,-1)
    hi=np.where(possible.any(1),o+(5-possible[:,::-1].argmax(1))*MIN-1,-1)
    exact=g.exact_trade_window.to_numpy()&hit&~conflict
    lo[exact]=hi[exact]=g.first_trade_hit_ms.to_numpy()[exact]
    kl=i[:,None]+np.arange(5)
    receipt=x["available_at"][kl,j[:,None]]
    with np.errstate(divide="ignore",invalid="ignore"):
        up=1e4*np.log(x["high"][kl,j[:,None]]/past[:,None])>=width[:,None]
        down=1e4*np.log(past[:,None]/x["low"][kl,j[:,None]])>=width[:,None]
        close=1e4*np.log(x["close"][kl,j[:,None]]/past[:,None])/width[:,None]
    up &= (receipt>0)&(receipt<end)
    down &= (receipt>0)&(receipt<end)
    col=possible.argmax(1)
    idx=np.arange(len(g))
    single=hit&(possible.sum(1)==1)
    side=np.select([single&up[idx,col]&~down[idx,col],single&down[idx,col]&~up[idx,col]],
                   ["up","down"],default="unknown")
    for e in np.flatnonzero(exact):
        tm,prices=trades[(o[e],j[e])]
        prices=prices[tm==lo[e]]
        d=1e4*np.log(prices/past[e])
        b_up=(d>=width[e]).any()
        b_down=(d<=-width[e]).any()
        side[e]=("up" if b_up else "down") if b_up!=b_down else "unknown"
    g=g.assign(asset_name=np.array(p["coins"])[j],status=status,first_hit_mask=mask,
               cross_lo=lo,cross_hi=hi,side=side,conflict=conflict,exact_cross=exact,
               anchor_price=past,band_bp=width,high_vol=width>=thresholds[j],
               utc_day=o//DAY)
    # Minute clocks use the archive's publication assumptions where measured clocks were unavailable.
    confirmation=pd.DataFrame(dict(origin=o,asset=j))
    for k in range(5):
        confirmation[f"close{k}"]=close[:,k].astype("float32")
        confirmation[f"ready{k}"]=receipt[:,k]
    date = p["origin"]
    inside=(date>=info["start_ms"]-1000)&(date<end)
    counters=dict(stage=stage, calendar_origins=int(inside.sum()),split_origins=len(ix),
                  outside_index_grid=int((inside&~np.isin(np.arange(len(date)),ix)).sum()),
                  inactive=int((~p["active"][ix]).sum()),
                  active_immature=int((p["active"][ix]&~mature[:,None]).sum()),eligible=len(f),
                  hit=int(hit.sum()),clear=int(clear.sum()),unknown=int((status=="unknown").sum()),
                  conflict=int(conflict.sum()),exact=int(exact.sum()), missing_anchor=int((~np.isfinite(past)).sum()))
    return g,confirmation,counters


def main():
    p,splits,y,known=panel_and_labels()
    source=capacity.replay.tape(p)
    trades=verified_trades()
    v=np.load(ZIP/"vol.npy",mmap_mode="r")[splits["tune"]]
    active=p["active"][splits["tune"]]
    thresholds=np.array([np.quantile(v[:,j][active[:,j]],.75) for j in range(len(p["coins"]))])
    all_, tracks, counts = [],[],[]
    for stage in ("tune","confirmation","reserve"):
        f,t,c=make_stage(p,splits,y,known,source,trades,stage,thresholds)
        all_.append(f)
        tracks.append(t)
        counts.append(c)
        print(stage,c,flush=True)
    full=pd.concat(all_,ignore_index=True)
    cats=[]
    refs=[]
    for group in (full.stage.eq("tune"),~full.stage.eq("tune")):
        f,e=episodes(full[group])
        e["set"]="development" if bool(group.iloc[0]) else "outer"
        cats.append(f)
        refs.append(e)
    pd.concat(cats).to_parquet(OUT/"event-opportunities.parquet",index=False,compression="zstd")
    pd.concat(refs).to_parquet(OUT/"episodes.parquet",index=False,compression="zstd")
    pd.concat(tracks).to_parquet(OUT/"native-close-clock.parquet",index=False,compression="zstd")
    pd.DataFrame(counts).to_csv(OUT/"coverage.csv",index=False)


if __name__=="__main__":
    main()
