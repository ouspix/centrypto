"""One predeclared grouped residual network and two tree comparators."""
import argparse
import time

import joblib
import numpy as np
import pandas as pd
import sklearn
import torch
from sklearn.ensemble import HistGradientBoostingClassifier
from torch import nn
from torch.nn import functional as F

from dataset import KEY, OUT, SCALING, frame, groups, save_json


def sample(tag):
    f = frame(tag)
    origins, group, ix = groups(f)
    c = pd.read_parquet(OUT/f"{tag}-races.parquet")
    np.testing.assert_array_equal(origins, c.origin)
    x = np.load(OUT/f"{tag}-x.npy", mmap_mode="r")
    return f, group, ix, c, x


def boosting():
    return HistGradientBoostingClassifier(max_iter=80, max_leaf_nodes=31, min_samples_leaf=100,
                                          early_stopping=False, random_state=7)


def trees():
    start = time.monotonic()
    f, group, _, races, x = sample("train")
    outer = frame("outer")
    test = np.load(OUT/"outer-x.npy", mmap_mode="r")
    frozen = pd.read_parquet(SCALING/"opportunity-scores.parquet", columns=KEY+["stage","price_all_large"])
    pd.testing.assert_frame_equal(outer[KEY+["stage"]], frozen[KEY+["stage"]])
    y = races.winner.to_numpy()[group]
    side = np.load(OUT/"train-side.npy")
    known = y >= 0
    winner = boosting().fit(x[known], (y[known] == f.asset.to_numpy()[known]).astype(int))
    good = side >= 0
    direction = boosting().fit(x[good], side[good])
    joblib.dump((winner, direction), OUT/"trees.joblib", compress=3)
    pred = frozen.rename(columns={"price_all_large":"frozen_coin"}).copy()
    pred["tree_coin"] = winner.predict_proba(test)[:,1]
    pred["tree_up"] = direction.predict_proba(test)[:,1]
    pred["majority_up"] = float(side[good].mean())
    pred.to_parquet(OUT/"tree-scores.parquet", index=False)
    save_json("tree-fit.json", dict(coin_rows=int(known.sum()), side_rows=int(good.sum()),
              coin_positives=int((y[known] == f.asset.to_numpy()[known]).sum()),
              up_rate=float(pred.majority_up.iloc[0]), seconds=time.monotonic()-start, sklearn=sklearn.__version__))


class Block(nn.Module):
    def __init__(self, h):
        super().__init__()
        self.layers = nn.Sequential(nn.LayerNorm(h), nn.Linear(h,h), nn.GELU(), nn.Linear(h,h))

    def forward(self, x):
        return x + self.layers(x)


class WarningNet(nn.Module):
    def __init__(self, n, h=128):
        super().__init__()
        self.input = nn.Linear(n, h)
        self.local = Block(h)
        self.mix = nn.Linear(2*h, h)
        self.shared = nn.Sequential(Block(h), Block(h), nn.LayerNorm(h))
        self.per_coin = nn.Linear(h, 3)
        self.none = nn.Linear(h, 1)

    @staticmethod
    def pool(z, mask):
        return (z * mask.unsqueeze(-1)).sum(1) / mask.sum(1,keepdim=True).clamp(min=1)

    def contract_features(self, x, mask):
        v = self.local(self.input(x))
        peer = self.pool(v, mask)
        return self.shared(self.mix(torch.cat([v, peer[:,None].expand_as(v)], -1)))

    def warning_scores(self, z, mask):
        rank, move, up = self.per_coin(z).unbind(-1)
        logits = torch.cat([rank.masked_fill(~mask, -1e8), self.none(self.pool(z, mask))], 1)
        return logits, move, up

    def forward(self, x, mask):
        return self.warning_scores(self.contract_features(x, mask), mask)


def encode(x, mu, sigma, device):
    # Bound transient host memory while copying sizable panels to the accelerator.
    arr = torch.empty((len(x), len(mu)*2), dtype=torch.float32, device=device)
    for i in range(0, len(x), 100000):
        z = x[i:i+100000]
        scale = np.clip((z-mu)/sigma,-12,12)
        val = np.column_stack((np.nan_to_num(scale), ~np.isfinite(z)))
        arr[i:i+len(z)] = torch.from_numpy(val).to(device)
    return arr


def infer(net, inputs, ix, device):
    net.eval()
    n = (ix>=0).sum()
    c = np.empty(n, np.float32)
    s = np.empty_like(c)
    with torch.inference_mode():
        for i in range(0,len(ix),256):
            idx = torch.as_tensor(ix[i:i+256], device=device)
            mask = idx >= 0
            rank, _, side = net(inputs[idx.clamp(min=0).long()], mask)
            k = idx[mask].cpu().numpy()
            c[k] = rank.softmax(1)[:,:14][mask].cpu().numpy()
            s[k] = side.sigmoid()[mask].cpu().numpy()
    return c, s


def choose(coin, up, ix, joint=True):
    score = coin * np.maximum(up,1-up) if joint else coin
    return ix[np.arange(len(ix)), np.where(ix>=0, score[ix], -np.inf).argmax(1)]


def netfit():
    start = time.monotonic()
    torch.manual_seed(7)
    torch.set_num_threads(5)
    torch.use_deterministic_algorithms(True)
    torch.set_float32_matmul_precision("high")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    f, _, ix, races, x = sample("train")
    dev, _, di, development, dx = sample("tune")
    mu, sigma = np.nanmean(x, axis=0, dtype=np.float64).astype("float32"), np.maximum(
        np.nanstd(x, axis=0,dtype=np.float64).astype("float32"), 1e-4)
    assert np.isfinite(mu).all() and np.isfinite(sigma).all()
    np.savez(OUT/"normalization.npz", mean=mu, sd=sigma)
    inputs, inputs_dev = encode(x,mu,sigma,device), encode(dx,mu,sigma,device)
    labels = torch.as_tensor(races.winner.to_numpy().copy(), device=device).long()
    moves = torch.as_tensor(f.target.to_numpy().copy(), device=device).float()
    sides = torch.as_tensor(np.load(OUT/"train-side.npy"), device=device).float()
    train_ix = torch.as_tensor(ix, device=device)
    net = WarningNet(inputs.shape[1]).to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=.001)
    rng = np.random.default_rng(7)
    fits = []
    best = -1
    for epoch in range(1,7):
        order = rng.permutation(len(ix))
        net.train()
        for start_batch in range(0,len(ix),256):
            step = torch.as_tensor(order[start_batch:start_batch+256], device=device)
            idx = train_ix[step]
            mask = idx>=0
            rows = idx.clamp(min=0).long()
            rank, move, side = net(inputs[rows],mask)
            target = labels[step]
            valid = target>=0
            rank_loss = F.cross_entropy(rank, target.clamp(min=0), reduction="none")
            loss = (rank_loss*valid).sum()/valid.sum().clamp(min=1)
            for logits, target in ((move, moves[rows]),(side,sides[rows])):
                valid = mask & (target>=0)
                piece = F.binary_cross_entropy_with_logits(logits,target.clamp(min=0),reduction="none")
                loss = loss + (piece*valid).sum()/valid.sum().clamp(min=1)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        c, p = infer(net, inputs_dev, di, device)
        pick = choose(c,p,di)
        hits = int(((dev.asset.to_numpy()[pick] == development.winner) &
                    ((p[pick]>=.5).astype(int) == development.side)).sum())
        fits.append(dict(epoch=epoch, april_alerts=len(pick), april_joint=hits, seconds=time.monotonic()-start))
        print(fits[-1], flush=True)
        if hits > best:
            best, best_epoch = hits, epoch
            torch.save(net.state_dict(), OUT/"network.pt")
    pd.DataFrame(fits).to_csv(OUT/"epochs.csv",index=False)
    net.load_state_dict(torch.load(OUT/"network.pt", weights_only=True,map_location=device))
    outer = frame("outer")
    _, _, oi = groups(outer)
    ox = np.load(OUT/"outer-x.npy",mmap_mode="r")
    c, p = infer(net,encode(ox,mu,sigma,device),oi,device)
    outer[KEY+["stage"]].assign(net_coin=c,net_up=p).to_parquet(OUT/"net-scores.parquet",index=False)
    save_json("network-fit.json",dict(parameters=sum(v.numel() for v in net.parameters()), epochs=6,
        chosen_epoch=best_epoch, train_clocks=len(ix), train_rows=len(f), known_races=int((races.winner>=0).sum()),
        known_winners=int(races.winner.between(0,13).sum()), side_rows=int((sides>=0).sum()),
        move_rows=int((moves>=0).sum()), torch=torch.__version__, gpu=torch.cuda.get_device_name() if device.type=="cuda" else "CPU",
        seconds=time.monotonic()-start))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("family", choices=["trees","net"])
    args = parser.parse_args()
    (trees if args.family=="trees" else netfit)()
