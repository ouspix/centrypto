"""Matched pointwise and grouped rank fits, and April contract calibration."""
import time
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F
from sklearn.linear_model import LogisticRegression

from warning_data import FULL_PRICE, OUT, frame, matrix, write_scores


def log_odds(p):
    p = np.clip(np.asarray(p), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def make_groups(f):
    code = pd.factorize(f.origin, sort=False)[0]
    a = f.asset.to_numpy(dtype=int)
    grouped = np.full((code.max() + 1, 14), -1, dtype="int32")
    grouped[code, a] = np.arange(len(f))
    valid = grouped >= 0
    known = f.target.to_numpy()[grouped] >= 0
    use = (valid.sum(1) >= 2) & (known | ~valid).all(1)
    return grouped[use]


def train_pair(train, x_train, x_outer):
    groups = make_groups(train)
    rows = groups[groups >= 0]
    y = train.target.to_numpy()
    mean = np.nanmean(x_train[rows], axis=0)
    sd = np.maximum(1e-4, np.nanstd(x_train[rows], axis=0))

    def tensor(z):
        scale = np.clip((z - mean) / sd, -12, 12)
        return torch.from_numpy(np.concatenate([np.nan_to_num(scale), np.isnan(z)], axis=1))

    inputs = tensor(x_train)
    test = tensor(x_outer)
    labels = torch.from_numpy(y.astype("float32"))
    scores, fits = {}, []
    for name in ("mlp_point", "mlp_rank"):
        start = time.monotonic()
        torch.manual_seed(7)
        net = nn.Sequential(nn.Linear(inputs.shape[1], 32), nn.ReLU(), nn.Linear(32, 1))
        optim = torch.optim.AdamW(net.parameters(), lr=0.003)
        rng = np.random.default_rng(7)
        for epoch in range(3):
            order = rng.permutation(len(groups))
            for j in range(0, len(groups), 512):
                idx = torch.from_numpy(groups[order[j:j + 512]])
                real = idx >= 0
                scores_all = net(inputs[idx]).squeeze(-1)
                target = labels[idx]
                loss = F.binary_cross_entropy_with_logits(scores_all[real], target[real])
                if name == "mlp_rank":
                    positive = real & target.eq(1)
                    use = positive.any(dim=1)
                    if use.any():
                        s = scores_all[use]
                        total = s.masked_fill(~real[use], -torch.inf).logsumexp(1)
                        good = s.masked_fill(~positive[use], -torch.inf).logsumexp(1)
                        loss = loss + (total - good).mean()
                optim.zero_grad()
                loss.backward()
                optim.step()
            print(name, epoch + 1, float(loss.detach()), flush=True)
        with torch.no_grad():
            scores[name] = net(test).squeeze(1).numpy()
        fits.append(dict(arm=name, fit_rows=len(rows), positives=int(y[rows].sum()),
                         groups=len(groups), seconds=time.monotonic() - start))
    return scores, fits


def main():
    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    train, tune, outer = (frame(p) for p in ("train", "tune", "outer"))
    scores, fits = train_pair(train, matrix("train", "price"), matrix("outer", "price"))
    y = tune.target.to_numpy()
    known = y >= 0
    logs = [log_odds(pd.read_parquet(OUT / f)[FULL_PRICE])
            for f in ("tune-scaling.parquet", "scores-scaling.parquet")]
    for name in ("calibration_global", "calibration_contract"):
        start = time.monotonic()
        def design(p, x):
            if name == "calibration_global":
                return x[:, None]
            return np.column_stack((x, np.eye(14)[p.asset.to_numpy(dtype=int)]))
        fit, test = [design(f, z) for f, z in zip((tune, outer), logs)]
        model = LogisticRegression(C=0.1, max_iter=500).fit(fit[known], y[known])
        scores[name] = model.decision_function(test)
        fits.append(dict(arm=name, fit_rows=int(known.sum()), positives=int(y[known].sum()),
                         seconds=time.monotonic() - start))
    np.testing.assert_array_equal(np.argsort(logs[1]), np.argsort(scores["calibration_global"]))
    write_scores("ranking", scores, fits)


if __name__ == "__main__":
    main()
