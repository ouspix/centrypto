"""Rescore the frozen forecast families against the price-only scenarios."""
import numpy as np
import pandas as pd

from replay import BASE, DAY, MIN
from common import RT, months, blocks
from data import GROUPS, TARGETS, HORIZONS
from followup_labels import OUT, PREV, SCENARIOS

KEY = ["origin", "asset"]
RISK_Q = (.5, .8, .95)
SIDE_Q = (.1, .5, .9)
CALENDAR = dict((tag, c) for tag, _, _, c in months())


def pin(y, p, q):
    e = y[:, None] - np.asarray(p)
    return np.maximum(e * q, e * (np.asarray(q) - 1)).mean(axis=1)


class Scorebook:
    def __init__(self):
        self.days = []

    def add(self, suite, target, fold, ref, arm, scope, scenario, subgroup, date, one, two):
        f = pd.DataFrame(dict(day=date, ref_loss=one, arm_loss=two))
        f = f.dropna()
        if f.empty:
            return
        f["gain"] = f.ref_loss - f.arm_loss
        daily = f.groupby("day").agg(n=("gain", "size"), gain=("gain", "mean"),
                                    ref_loss=("ref_loss", "mean"), arm_loss=("arm_loss", "mean"))
        self.days.append(daily.reset_index().assign(study=suite, target=target, fold=fold, ref=ref, arm=arm,
                                                     scope=scope, scenario=scenario, population=subgroup))

    def publish(self, prefix):
        f = pd.concat(self.days, ignore_index=True)
        f.to_csv(OUT / (prefix + "-daily.csv"), index=False)
        by = ["study", "target", "ref", "arm", "scope", "scenario", "population"]
        cols = dict(rows=("n", "sum"), days=("day", "size"), gain=("gain", "mean"),
                    ref_loss=("ref_loss", "mean"), arm_loss=("arm_loss", "mean"))
        fold = f.groupby(by + ["fold"], sort=False).agg(**cols).reset_index()
        total = f.groupby(by, sort=False).agg(**cols).reset_index()
        assert not f.duplicated(by + ["day"]).any()
        fold.to_csv(OUT / (prefix + "-folds.csv"), index=False)
        total.to_csv(OUT / (prefix + "-scores.csv"), index=False)
        records = []
        for keys, g in f.loc[f.population.eq("combined")].groupby(by, sort=False):
            z = g.set_index("day").gain
            full = z.reindex(range(z.index.min(), z.index.max() + 1))
            records.extend(dict(zip(by, keys), **r) for r in blocks(full.to_numpy()))
        pd.DataFrame(records).to_csv(OUT / (prefix + "-blocks.csv"), index=False)


def arm_dict(f, key="arm"):
    return {str(k): g.set_index(KEY).sort_index() for k, g in f.groupby(key, sort=False)}


def checked_keys(a, b):
    if not a.index.is_unique or not a.index.equals(b.index):
        raise ValueError("unmatched or duplicated forecast keys")


class Replay:
    def __init__(self):
        with np.load(OUT / "labels.npz") as f:
            self.data = {k: f[k] for k in f.files if k.endswith(("_label", "_ready")) and "_bar_" not in k}
            self.times = f["origin"]
        self.book = Scorebook()

    def labels(self, index, fold, name):
        o = index.get_level_values("origin").to_numpy()
        coin = index.get_level_values("asset").to_numpy()
        pos = np.searchsorted(self.times, o)
        np.testing.assert_array_equal(self.times[pos], o)
        cut = CALENDAR[fold]
        j = TARGETS.index(name)
        labels = {}
        for tag in SCENARIOS:
            y = self.data[tag + "_label"][pos, coin, j]
            ready = self.data[tag + "_ready"][pos, coin, j]
            labels[tag] = np.where((ready > 0) & (ready < cut) & (o + HORIZONS[j]*MIN < cut), y, np.nan)
        return labels

    def pairs(self, suite, name, fold, arms, comparisons, quantiles):
        first = next(iter(arms.values()))
        for f in arms.values():
            checked_keys(first, f)
        labels = self.labels(first.index, fold, name)
        day = first.index.get_level_values("origin").to_numpy() // DAY
        qa = [f"q{i}" for i in range(len(quantiles))]
        for k, f in arms.items():
            if "published" in f:
                existing = f.published.notna().to_numpy()
                got = pin(labels["original"], f[qa], quantiles)
                np.testing.assert_allclose(got[existing], f.published.to_numpy()[existing], rtol=2e-6, atol=3e-5,
                                           err_msg=f"{suite} {name} {fold} {k} archived loss")
        for a, b, scope in comparisons:
            f, g = arms[a], arms[b]
            eligible = np.isfinite(f[qa]).all(axis=1).to_numpy() & np.isfinite(g[qa]).all(axis=1).to_numpy()
            if scope != "all":
                eligible &= f[scope].to_numpy(dtype=bool)
            observed = eligible & np.isfinite(labels["original"])
            for tag, y in labels.items():
                valid = eligible & np.isfinite(y)
                av = pin(y, f[qa], quantiles)
                bv = pin(y, g[qa], quantiles)
                groups = [("combined", valid)]
                if tag != "original":
                    groups.append(("inferred", valid & ~observed))
                for pop, m in groups:
                    self.book.add(suite, name, fold, a, b, scope, tag, pop, day[m], av[m], bv[m])

    def monthly(self):
        path = PREV / "ladder"
        atlas = pd.read_parquet(RT / "program-closeout" / "atlas-opportunities.parquet")
        har = pd.read_parquet(PREV / "har-rv-opportunities.parquet")
        transport = pd.read_parquet(PREV / "transport-opportunities.parquet")
        pool = pd.read_parquet(PREV / "pool-opportunities.parquet")
        for tag, _, _, _ in months():
            for name in TARGETS:
                cols = [*KEY, "arm", "q0", "q1", "q2", "loss"]
                f = pd.read_parquet(path / (tag + ".parquet"), columns=cols, filters=[("target", "==", name)])
                arms = arm_dict(f.rename(columns={"loss": "published"}))
                pairs = [("recent_volatility", k, "all") for k in arms if k != "recent_volatility"]
                pairs += [("ridge", "tree", "all")]
                q = SIDE_Q if name in ("signed5", "endpoint15", "endpoint60", "endpoint240") else RISK_Q
                self.pairs("ladder", name, tag, arms, pairs, q)
                if name == "rv60":
                    arms["har"] = har[har.fold == tag].set_index(KEY).sort_index().rename(columns={"loss": "published"})
                    self.pairs("har", name, tag, arms, [("har", "tree", "all"), ("recent_volatility", "har", "all")], q)

            m = pd.read_parquet(PREV / "modalities" / (tag+".parquet"))
            arms = arm_dict(m.rename(columns={"loss": "published"}))
            pairs = [("recent_volatility", "core", "all"), ("core", "joint", "all"), ("core", "joint_delay", "all")]
            for k in GROUPS:
                pairs.extend((a, b, s) for a, b in [(k+"_mask", k+"_value"), ("drop_"+k, "joint")] for s in ("all", "has_"+k))
                pairs.append(("drop_"+k+"_delay", "joint_delay", "all"))
            self.pairs("modality", "size5", tag, arms, pairs, (.8,))

            representation = pd.read_parquet(PREV / "representation" / (tag+".parquet"))
            for seed, g in representation.groupby("seed"):
                rr = arm_dict(g.rename(columns={"q80": "q0", "loss": "published"}))
                rr.update({k: arms[k] for k in ("core", "recent_volatility")})
                pairs = [("raw","fixed"), ("fixed","learned"), ("raw","learned"), ("raw","summary"),
                         ("raw","attention"), ("summary","attention")]
                pairs.extend((ref, arm) for ref in ("core", "recent_volatility") for arm in ("raw","fixed","learned","summary","attention"))
                self.pairs(f"dsp_seed_{seed}", "size5", tag, rr, [(a,b,"all") for a,b in pairs], (.8,))

            z = atlas[atlas.fold == tag].set_index(KEY).sort_index()
            keys = ("calibrated_tree", "continuous", "state", "ordered", "unordered")
            aa = {k: z[[k+"_q80",k+"_loss"]].set_axis(["q0","published"], axis=1) for k in keys}
            pairs = [("calibrated_tree","continuous"),("continuous","state"),("continuous","ordered"),
                     ("state","ordered"),("unordered","ordered")]
            self.pairs("atlas", "rv60", tag, aa, [(a,b,"all") for a,b in pairs], (.8,))

            z = transport[transport.fold == tag].set_index(KEY).sort_index()
            keys = ("vol","zero","adapted","supervised")
            aa = {k: z[[k+"0",k+"1",k+"2","loss_"+k]].set_axis(["q0","q1","q2","published"], axis=1) for k in keys}
            for f in aa.values():
                f["high_vol"] = z.high_vol
            pairs = [("vol","zero"),("zero","adapted"),("supervised","zero")]
            self.pairs("held_contract", "rv60", tag, aa, [(a,b,s) for a,b in pairs for s in ("all","high_vol")], RISK_Q)

            z = pool[pool.fold == tag].set_index(KEY).sort_index()
            aa = {k: z[[k]].rename(columns={k:"q0"}) for k in ("individual","pooled")}
            self.pairs("pool", "size5", tag, aa, [("individual","pooled","all")], (.8,))
            print(f"Frozen family replay {tag} complete", flush=True)

    def direction(self):
        f = pd.read_parquet(BASE / "outcome-comparison.parquet")
        d = pd.read_parquet(PREV / "direction-diagnostics.parquet")
        f = f.merge(d[["origin", "coin", "prior_cal", "adjusted_cal", "full_hour"]], on=["origin", "coin"], validate="one_to_one")
        from history import load_panel
        ids = pd.Categorical(f.coin, categories=load_panel()["coins"]).codes
        f["asset"] = ids
        pairs = [("prior","adjusted"),("prior_cal","adjusted_cal"),("prior","prior_cal")]
        for fold, z in f.groupby("fold", sort=False):
            days = z.origin.to_numpy() // DAY
            index = pd.MultiIndex.from_frame(z[KEY])
            rv = self.labels(index, fold, "rv60")
            for tag, col in zip(SCENARIOS, ("original","requested_parity","only_aggregate_consistent")):
                resolved = z[col].isin(["upper","lower"]).to_numpy()
                has_side_original = z.original.isin(["upper","lower"]).to_numpy()
                y = z[col].eq("upper").to_numpy(dtype=float)
                full = z.full_hour.to_numpy() if tag == "original" else (z.full_hour.to_numpy() | np.isfinite(rv[tag]))
                for a, b in pairs:
                    av = (z[a].to_numpy() - y)**2
                    bv = (z[b].to_numpy() - y)**2
                    for scope, scope_mask in [("available", resolved), ("complete_hour", resolved & full)]:
                        groups = [("combined", scope_mask)]
                        if tag != "original":
                            original_group = has_side_original
                            if scope == "complete_hour":
                                original_group = original_group & z.full_hour.to_numpy()
                            groups.append(("inferred", scope_mask & ~original_group))
                        for group, m in groups:
                            self.book.add("direction", "direction60", fold, a, b, scope, tag, group, days[m], av[m], bv[m])

    def run(self):
        self.monthly()
        self.direction()
        self.book.publish("frozen")


if __name__ == "__main__":
    Replay().run()
