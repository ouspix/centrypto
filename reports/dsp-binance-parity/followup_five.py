"""Replay the December 1 close forecasts and reconstruct its five fixed path predictors."""
import json
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, HistGradientBoostingClassifier

from followup_labels import OUT, ZIP, RT, BAR_NAMES, SCENARIOS
from followup_score import Scorebook, pin
from common import DAY, pq
from history import load_panel

TAUS = (.5, .8, .95)
STAGES = ("confirmation","reserve")
ZIP_NAMES = ("current", "recent-volatility", "stack-diverse", "stack-filtered-gru", "stack-tree")


def prediction(arm, stage, key):
    with np.load(ZIP / "predictions" / arm / (stage+".npz")) as f:
        return f[key]


class Five:
    def __init__(self):
        self.panel = load_panel()
        self.s = np.load(RT / "five-minute-14/indices.npz")
        self.splits = json.loads((RT / "five-minute-14/splits.json").read_text())["partitions"]
        self.old = dict(np.load(ZIP / "path-risk/outcomes.npz"))
        self.new = dict(np.load(OUT / "labels.npz"))
        self.m = np.load(ZIP / "panel/target_mask.npy", mmap_mode="r")[:, :, 0]
        self.y = np.load(ZIP / "panel/targets.npy", mmap_mode="r")[:, :, 0]
        self.clock = np.load(ZIP / "panel/label_end.npy", mmap_mode="r")[:, :, 0]
        self.vol = np.load(ZIP / "vol.npy", mmap_mode="r")
        self.x = np.load(ZIP / "tabular.npy", mmap_mode="r")
        self.book = Scorebook()

    def cuts(self, stage):
        rows = self.s[stage]
        end = self.splits[stage]["end_ms"]
        return rows, end

    def days(self, rows):
        return np.broadcast_to(self.panel["origin"][rows,None]//DAY, self.panel["active"][rows].shape)

    def transplant(self, out, scenario, rows, key, j=None):
        data = self.new[scenario+"_"+key]
        window = self.new["row"]
        covered = (rows >= window[0]) & (rows <= window[-1])
        idx = np.searchsorted(window, rows[covered])
        u = data[idx] if j is None else data[idx,:,j]
        out[covered] = u
        return out

    def close(self):
        for stage in STAGES:
            rows, cut = self.cuts(stage)
            active = self.panel["active"][rows]
            known0 = active & self.m[rows] & (self.clock[rows] < cut)
            d = self.days(rows)
            for k, key in enumerate(("ret", "risk")):
                q = (.1,.5,.9) if key == "ret" else TAUS
                forecasts = {name: prediction(name,stage,key) for name in ZIP_NAMES}
                original = self.y[rows] if k == 0 else np.abs(self.y[rows])
                for tag in SCENARIOS:
                    v, r = np.where(self.m[rows], original, np.nan), self.clock[rows].copy()
                    self.transplant(v, tag, rows, "label", k)
                    self.transplant(r, tag, rows, "ready", k)
                    known = active & np.isfinite(v) & (r > 0) & (r < cut)
                    assert np.array_equal(known, known0) if tag == "original" else (known[known0]).all()
                    losses = {name: pin(v[known], p[known], q) for name,p in forecasts.items()}
                    use = ~known0[known]
                    pairs = [("recent-volatility","current")]
                    pairs.extend((ref,name) for ref in ("current","recent-volatility") for name in ZIP_NAMES[2:])
                    for a,b in pairs:
                        self.book.add("dec1_close",key,stage,a,b,"all",tag,"combined",d[known],losses[a],losses[b])
                        if tag != "original":
                            self.book.add("dec1_close",key,stage,a,b,"all",tag,"inferred",d[known][use],losses[a][use],losses[b][use])

    def path(self, stage, k, scenario):
        rows, cut = self.cuts(stage)
        y = self.old["barrier"][rows].copy() if k == 4 else self.old["targets"][rows,:,k].copy()
        clock_index = int(k >= 3)
        r = self.old["receipts"][rows,:,clock_index].copy()
        if scenario != "original":
            self.transplant(y,scenario,rows,"timing" if k == 4 else "bar",None if k == 4 else k)
            self.transplant(r,scenario,rows,"bar_ready",clock_index)
        m = self.panel["active"][rows] & ((y > 0) if k == 4 else np.isfinite(y)) & (r > 0) & (r < cut)
        return rows,y,m

    def intrinsic(self):
        expected = pd.read_csv(ZIP / "path-risk/scores.csv").set_index(["target", "stage"])
        store = []
        for k, name in enumerate(BAR_NAMES):
            rows, y, used = self.path("train",k,"original")
            xfit = self.x[rows][used].astype(np.float32)
            if k < 4:
                label = y[used]/self.vol[rows][used]
                models = [HistGradientBoostingRegressor(loss="quantile",quantile=t,max_iter=36,max_leaf_nodes=15,
                    min_samples_leaf=150,early_stopping=False,random_state=7).fit(xfit,label) for t in TAUS]
            else:
                model = HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,
                    early_stopping=False,random_state=7).fit(xfit,y[used])
                np.testing.assert_array_equal(model.classes_,np.arange(1,7))
            del xfit
            tune,v,m = self.path("tune",k,"original")
            tune_width = prediction("current","tune","risk")[:,:,0]
            if k < 4:
                def calibrate(scale):
                    return np.stack([np.quantile(v[:,i][m[:,i]]/scale[:,i][m[:,i]],TAUS) for i in range(v.shape[1])])
                cal = [calibrate(self.vol[tune]),calibrate(np.maximum(.25,tune_width))]
            else:
                def calibrate(scale):
                    scale,y = scale[m],v[m]
                    edges = np.quantile(scale,np.arange(.1,1,.1))
                    group = np.searchsorted(edges,scale)
                    cdf = np.stack([(y[group==j,None]<=np.arange(1,6)).mean(0) if np.any(group==j) else np.zeros(5)
                                    for j in range(10)])
                    return edges,cdf
                cal = [calibrate(self.vol[tune]),calibrate(tune_width/self.vol[tune])]
            for stage in STAGES:
                rows, _, base = self.path(stage,k,"original")
                _, _, union = self.path(stage,k,"parity")
                assert union[base].all()
                width = prediction("current",stage,"risk")[:,:,0]
                x = self.x[rows][union].astype(np.float32)
                if k < 4:
                    p = dict(vol=(self.vol[rows,:,None]*cal[0])[union],current=(np.maximum(.25,width)[:,:,None]*cal[1])[union],
                             specialized=np.sort(np.stack([mod.predict(x) for mod in models],1),axis=1)*self.vol[rows][union,None])
                else:
                    p = {nm:cdf[np.searchsorted(edges,score)] for (nm,(edges,cdf)),score in zip(zip(("vol","current"),cal),
                        (self.vol[rows][union],(width/self.vol[rows])[union]))}
                    p["specialized"] = model.predict_proba(x).cumsum(axis=1)[:,:5]
                del x
                d = self.days(rows)[union]
                for tag in SCENARIOS:
                    _, y, m = self.path(stage,k,tag)
                    assert union[m].all()
                    pick = m[union]
                    v = y[union]
                    losses = {nm:(pin(v,q,TAUS) if k<4 else ((v[:,None]<=np.arange(1,6))-q).__pow__(2).mean(axis=1))
                              for nm,q in p.items()}
                    if tag == "original":
                        old = expected.loc[(name,stage)]
                        assert m.sum() == old.n
                        for nm,l in losses.items():
                            found = pd.Series(l[pick]).groupby(d[pick]).mean().mean()
                            np.testing.assert_allclose(found,old[nm],rtol=0,atol=5e-7,err_msg=f"{name} {stage} {nm}")
                    for nm in ("vol","current"):
                        self.book.add("dec1_intrabar",name,stage,nm,"specialized","all",tag,"combined",
                                      d[pick],losses[nm][pick],losses["specialized"][pick])
                        added = pick & ~base[union]
                        if tag!="original":
                            self.book.add("dec1_intrabar",name,stage,nm,"specialized","all",tag,"inferred",
                                          d[added],losses[nm][added],losses["specialized"][added])
                time = np.broadcast_to(self.panel["origin"][rows,None],union.shape)
                asset = np.broadcast_to(np.arange(union.shape[1]),union.shape)
                width_p = p["specialized"].shape[1]
                store.append(pd.DataFrame(dict(origin=time[union],asset=asset[union],target=name,stage=stage,
                    **{nm+str(j):q[:,j] for nm,q in p.items() for j in range(width_p)})))
            print(name, "frozen procedure reproduced", flush=True)
        pq(pd.concat(store),OUT/"five-intrabar-predictions.parquet")

    def main(self):
        self.close()
        self.intrinsic()
        self.book.publish("five")


if __name__ == "__main__":
    Five().main()
