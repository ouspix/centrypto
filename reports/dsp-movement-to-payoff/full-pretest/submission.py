"""Build the verified per-submission targets or fit them with the frozen trainer."""
import argparse
import json
import runpy

import numpy as np
import pandas as pd

from dense_panel import ar, OUT, EVID, HERE, JUL, CUTOFF, endpoints, prepare, setup_dirs, hashes


def build_panel():
    setup_dirs()
    meta = json.loads((EVID / "full-panel.json").read_text())
    reference = OUT / "full-dense.npz"
    assert ar.digest(reference) == meta["outputs"][str(reference.relative_to(ar.ROOT))]
    book = prepare(ar.START, CUTOFF - ar.MIN)
    marks, sources = endpoints(book)
    assert sources == meta["archive"]
    cancelled = np.isfinite(marks["known"]) & ~np.isfinite(marks["p2"])
    del marks, book
    with np.load(reference) as source:
        panel = {key: source[key] for key in source.files}
    t, target = panel["t"], panel["target"]
    eligible = panel["mask"] & panel["final_mature"][:, None, :]
    zero = cancelled[..., None] & eligible
    assert np.isnan(target[zero]).all()
    target[zero] = 0.
    panel["cancel"] = cancelled
    table = pd.read_csv(EVID / "full-coverage.csv")
    final = table[(table.period == "all pre-test refit") & (table.horizon == "all")].iloc[0]
    assert zero.sum() == final.cancellations
    assert np.isfinite(target[..., 0]).sum() == final.priced + final.cancellations
    panel_file = OUT / "submission-dense.npz"
    np.savez(panel_file, **panel)
    counts = []
    for label, rows, mature in (
        ("initial fit", t < JUL, panel["mature"]), ("development", t >= JUL, panel["mature"]),
        ("refit", t < CUTOFF, panel["final_mature"]),
    ):
        admitted = rows[:, None, None] & mature[:, None, :] & panel["mask"]
        known = admitted & np.isfinite(target[..., 0])
        n_zero = int((zero & admitted).sum())
        counts.append(dict(partition=label, clocks=int(known.any((1, 2)).sum()),
                           priced=int(known.sum()) - n_zero, cancelled=n_zero,
                           known_pairs=int(known.sum()), unknown=int((admitted & ~known).sum())))
    coverage = EVID / "submission-coverage.csv"
    pd.DataFrame(counts).to_csv(coverage, index=False)
    ar.savej(EVID / "submission-panel.json", dict(
        protocol=ar.digest(HERE / "REVIEW_PROTOCOL.md"), builder=ar.digest(HERE / "submission.py"),
        original=hashes([reference, EVID / "full-panel.json"]), archive=sources,
        outputs=hashes([panel_file, coverage]), counts=counts))
    print(pd.DataFrame(counts).to_string(index=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("dense_panel", "train"))
    if parser.parse_args().stage == "dense_panel":
        build_panel()
    else:
        trainer = runpy.run_path(str(HERE / "train.py"))
        trainer["main"]("submission")
