"""Bounded chronological refits of the archived gru-antialias architecture."""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F

HERE = Path(__file__).resolve().parent
RT = HERE.parents[1] / ".runtime/dsp-v3"
ZIP = RT / "zip-extension"
SOURCE = RT / "program-20261203/reference/source/research/dsp/examples/zip_extension/recurrent.py"
PRIOR = RT / "five-minute-14"
DAY = 86_400_000
TAU = np.array([.5, .8, .95])


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_array(directory, name):
    return np.load(directory / (name + ".npy"), mmap_mode="r")


def sample_origins(rows, n, rng):
    cuts = np.linspace(0, len(rows), n + 1, dtype=int)
    if len(rows) < n:
        raise ValueError(f"{len(rows)} fit origins, need {n}")
    chosen = rows[cuts[:-1] + (rng.random(n) * np.diff(cuts)).astype(int)]
    return rng.permutation(chosen)


def mature(rows, outcomes, cutoff):
    active, known, label_end, y = outcomes
    return (active[rows] & known[rows] & (label_end[rows] > 0) &
            (label_end[rows] < cutoff) & np.isfinite(y[rows]))


def archive_net(device, data, causal_active):
    # The archived script initializes a complete old experiment on import.
    # Load its verified class alone, with the original forward-pass globals.
    tree = ast.parse(SOURCE.read_text())
    node, = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Net"]
    scope = dict(nn=nn, F=F, torch=torch, dev=device, data=data, scales=(1, 3, 12),
                 active=causal_active, a=data[0].shape[1], f=data[0].shape[-1])
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), scope)
    return scope["Net"]


def fit(Net, seed, rows, valid, dev, dev_valid, signed, scale, cfg, device):
    start = time.monotonic()
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    model = Net(32, False, True, False).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001)
    taus = torch.tensor([.1, .5, .9, *TAU], device=device, dtype=torch.float32)
    best, state, history, seen = float("inf"), None, [], set()
    for epoch in range(cfg["epochs"]):
        sampled = sample_origins(rows, cfg["origins_per_epoch"], rng)
        seen.update(sampled.tolist())
        for training, order, mask in ((True, sampled, valid), (False, dev, dev_valid)):
            model.train(training)
            total, count = 0., 0
            for batch in np.array_split(order, int(np.ceil(len(order) / cfg["batch_origins"]))):
                ii = torch.as_tensor(batch, device=device)
                with torch.set_grad_enabled(training), torch.autocast(device.type, dtype=torch.bfloat16,
                                                                       enabled=device.type == "cuda"):
                    q = model(ii, True)
                    target = (signed[ii] / scale[ii])[..., None]
                    error = torch.cat((target.expand(-1, -1, 3), target.abs().expand(-1, -1, 3)), -1) - q
                    point = torch.maximum(taus * error, (taus - 1) * error).mean(-1)
                    mask_batch = mask[ii]
                    losses = point[mask_batch]
                    if training:
                        optimizer.zero_grad(set_to_none=True)
                        losses.mean().backward()
                        nn.utils.clip_grad_norm_(model.parameters(), 2)
                        optimizer.step()
                    total += float((losses.detach() * scale[ii][mask_batch]).sum())
                    count += len(losses)
            history.append(dict(epoch=epoch + 1, stage="fit" if training else "development",
                                joint_loss_bp=total / count, contract_origins=count))
            if not training and total / count < best:
                best = total / count
                state = copy.deepcopy(model.state_dict())
                best_epoch = epoch + 1
    model.load_state_dict(state)
    return model, history, best_epoch, np.array(sorted(seen)), time.monotonic() - start


def predict(model, rows, scale, device, batch_size):
    model.eval()
    out = []
    with torch.inference_mode(), torch.autocast(device.type, dtype=torch.bfloat16,
                                                 enabled=device.type == "cuda"):
        for i in range(0, len(rows), batch_size):
            ids = torch.as_tensor(rows[i:i + batch_size], device=device)
            out.append((model(ids, True)[..., 3:] * scale[ids, :, None]).cpu().numpy())
    return np.concatenate(out)


def pin(y, q):
    e = y[:, None] - q
    return np.maximum(TAU * e, (TAU - 1) * e).mean(1)


def block_ci(daily):
    rng = np.random.default_rng(20261204)
    draws = []
    for _, values in daily.groupby("month")["gain"]:
        x = values.to_numpy()
        n = len(x)
        ix = (rng.integers(n, size=(1999, (n + 6) // 7))[..., None] + np.arange(7)) % n
        draws.append(x[ix.reshape(1999, -1)[:, :n]].sum(axis=1))
    return np.quantile(np.sum(draws, axis=0) / len(daily), [.025, .975])


def run(out, device):
    start = time.monotonic()
    cfg = json.loads((HERE / "LEARNING_PROTOCOL.json").read_text())
    seal = json.loads((HERE / "LEARNING_SEAL.json").read_text())
    for fname, expected in seal["repo"].items():
        if digest(HERE / fname) != expected:
            raise ValueError(f"Sealed research source changed: {fname}")
    for fname, expected in seal["inputs"].items():
        if digest(RT / fname) != expected:
            raise ValueError(f"Archived input changed: {fname}")
    out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)
    torch.backends.cudnn.benchmark = False
    torch.use_deterministic_algorithms(True)
    torch.set_float32_matmul_precision("high")
    panel = ZIP / "panel"
    origins = read_array(panel, "times")
    active = read_array(panel, "active")
    known, signed, label_end = [read_array(panel, name)[..., 0] for name in
                                ("target_mask", "targets", "label_end")]
    outcomes = active, known, label_end, signed
    scale = read_array(ZIP, "vol")
    st = np.load(PRIOR / "indices.npz")
    assets = json.loads((panel / "panel.json").read_text())["asset_ids"]
    regime = np.stack([np.quantile(scale[st["train"], a][active[st["train"], a]], .75)
                       for a in range(len(assets))])
    data = [torch.as_tensor(read_array(ZIP, name).copy(), device=device)
            for name in ("features", "lowpass-3", "lowpass-12")]
    signed_dev = torch.as_tensor(np.nan_to_num(signed), device=device)
    scale_dev = torch.as_tensor(scale.copy(), device=device)
    Net = archive_net(device, data, torch.as_tensor(active.copy(), device=device))
    eras = {}
    for month in cfg["outer_months_utc"]:
        stage = "confirmation" if month < "2026-08" else "reserve"
        if stage not in eras:
            eras[stage] = {}
            for name in ("current", "stack-filtered-gru"):
                with np.load(ZIP / "predictions" / name / (stage + ".npz")) as tape:
                    eras[stage][name] = tape["risk"]
    fit_rows, details, tapes = [], [], []
    purge = cfg["purge_hours"] * 3_600_000
    for month in cfg["outer_months_utc"]:
        timestamp = pd.Timestamp(month + "-01", tz="UTC")
        a, b = [v.value // 1_000_000 for v in (timestamp, timestamp + pd.offsets.MonthBegin(1))]
        dev_start = a - cfg["development_days"] * DAY
        cutoff = dev_start - purge
        dev = np.flatnonzero((origins >= dev_start) & (origins < a - purge))
        dev_mask = mature(dev, outcomes, a - purge)
        dev = dev[dev_mask.any(1)]
        dev_full = np.zeros_like(known)
        dev_full[dev] = mature(dev, outcomes, a - purge)
        dev_valid = torch.as_tensor(dev_full, device=device)
        stage = "confirmation" if month < "2026-08" else "reserve"
        align = (origins[st[stage]] >= a) & (origins[st[stage]] < b)
        outer = st[stage][align]
        test = mature(outer, outcomes, b)
        baseline = {k: v[align] for k, v in eras[stage].items()}
        test &= np.isfinite(baseline["current"]).all(-1) & np.isfinite(baseline["stack-filtered-gru"]).all(-1)
        ii, jj = np.where(test)
        y = np.abs(signed[outer][test])
        tape = pd.DataFrame(dict(month=month, origin=origins[outer[ii]], asset=np.array(assets)[jj],
                                 actual=y, high=scale[outer][test] >= regime[jj],
                                 label_end=label_end[outer][test]))
        forecasts = {"current": baseline["current"][test], "frozen": baseline["stack-filtered-gru"][test]}
        for days in cfg["train_days"]:
            eligible = np.flatnonzero((origins >= cutoff - days * DAY) & (origins < cutoff) &
                                      (np.arange(len(origins)) >= 11 * 12))
            mask = mature(eligible, outcomes, cutoff)
            rows = eligible[mask.any(1)]
            full = np.zeros_like(known)
            full[eligible] = mask
            valid = torch.as_tensor(full, device=device)
            ensemble = []
            for seed in cfg["seeds"]:
                model, history, epoch, seen, seconds = fit(Net, seed, rows, valid, dev, dev_valid,
                                                          signed_dev, scale_dev, cfg, device)
                key = f"{month}-{days}-{seed}"
                torch.save(model.state_dict(), out / (key + ".pt"))
                result = predict(model, outer, scale_dev, device, cfg["batch_origins"])[test]
                ensemble.append(result)
                for quantile, v in zip((50, 80, 95), result.T):
                    tape[f"gru{days}_seed{seed}_q{quantile}"] = v
                fit_rows.append(dict(month=month, days=days, seed=seed, chosen_epoch=epoch,
                                     eligible_origins=len(rows), eligible_dates=len(np.unique(origins[rows] // DAY)),
                                     sampled_origins=len(seen), sampled_dates=len(np.unique(origins[seen] // DAY)),
                                     fit_start_ms=cutoff-days*DAY, fit_cutoff_ms=cutoff, dev_start_ms=dev_start,
                                     dev_cutoff_ms=a-purge, seconds=seconds))
                details.extend(dict(month=month, days=days, seed=seed, **r) for r in history)
                print(key, f"{seconds:.1f}s", "epoch", epoch, flush=True)
            forecasts[f"gru{days}"] = np.mean(ensemble, axis=0)
            forecasts[f"blend{days}"] = .75 * forecasts["current"] + .25 * forecasts[f"gru{days}"]
        for name, result in forecasts.items():
            assert np.isfinite(result).all() and (np.diff(result, axis=1) >= 0).all()
            for q, v in zip((50, 80, 95), result.T):
                tape[f"{name}_q{q}"] = v
                tape[f"{name}_covered{q}"] = y <= v
            tape[f"{name}_loss"] = pin(y, result)
        tapes.append(tape)
    predictions = pd.concat(tapes, ignore_index=True)
    if predictions.duplicated(["origin", "asset"]).any():
        raise ValueError("Duplicate outer opportunity")
    predictions.to_parquet(out / "predictions.parquet", index=False, compression="zstd")
    pd.DataFrame(fit_rows).to_csv(out / "fits.csv", index=False)
    pd.DataFrame(details).to_csv(out / "epochs.csv", index=False)
    rows, daily = [], []
    arms = list(forecasts)
    for cohort, subset in [("all", predictions), ("high", predictions[predictions.high])]:
        for group, g in [("pooled", subset), *subset.groupby("month", sort=True)]:
            for arm in arms:
                ref = "blend28" if arm == "blend112" else "frozen"
                for comparator in dict.fromkeys(("frozen", ref)):
                    temp = pd.DataFrame(dict(month=g.month, day=g.origin // DAY, loss=g[arm+"_loss"],
                                             gain=g[comparator+"_loss"]-g[arm+"_loss"]))
                    for q in (50, 80, 95):
                        temp[f"cover{q}"] = g[f"{arm}_covered{q}"].astype(float)
                    d = temp.groupby(["month", "day"], as_index=False).mean()
                    lo, hi = block_ci(d)
                    if group == "pooled":
                        daily.append(d.assign(cohort=cohort, arm=arm, comparator=comparator))
                    rows.append(dict(cohort=cohort, month=group, arm=arm, comparator=comparator,
                                     row_count=len(g), day_count=len(d), loss_bp=d.loss.mean(), gain_bp=d.gain.mean(),
                                     low7_bp=lo, high7_bp=hi, **{f"cover{q}":d[f"cover{q}"].mean() for q in (50,80,95)}))
    pd.DataFrame(rows).to_csv(out / "scores.csv", index=False)
    pd.concat(daily).to_csv(out / "daily.csv", index=False)
    (out / "run.json").write_text(json.dumps(dict(device=str(device), torch=torch.__version__,
        accelerator=torch.cuda.get_device_name(device) if device.type == "cuda" else None,
        cuda_peak_bytes=torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None,
        seconds=time.monotonic()-start, rows=len(predictions), assets=assets), indent=2)+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--device", default="cuda")
    args = cli.parse_args()
    run(args.out, torch.device(args.device))
