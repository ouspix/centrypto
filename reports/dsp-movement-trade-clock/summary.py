"""Summarize recovery by window, method and frozen model."""
import json

import pandas as pd

from trade_input import CACHE, OUT, PRIMARY, UNCERTAIN, decisions


def main():
    before = decisions()
    replayed = pd.read_parquet(OUT / "replayed-alerts.parquet")
    repairs = pd.read_csv(OUT / "recovery-ledger.csv")
    requested = pd.read_parquet(OUT / "requested-alerts.parquet")
    snapshots = pd.DataFrame([json.loads(f.read_text()) for f in sorted(CACHE.glob("*.json"))])
    snapshots.drop(columns="windows", errors="ignore").to_csv(OUT / "date-coverage.csv", index=False)
    repairs = repairs.assign(has_first_trade=repairs.accepted & repairs.exact_ms.ge(0))
    repairs.groupby(["method", "accepted"]).agg(
        windows=("origin", "size"), exact_crosses=("has_first_trade", "sum")).to_csv(
            OUT / "recovery-summary.csv")
    keys = ["arm", "origin", "asset"]
    tracks = before[keys + ["stage", "status"]].merge(
        replayed[keys + ["status"]], on=keys, suffixes=("_old", "_new"), validate="one_to_one")
    was_uncertain = tracks[tracks.status_old.isin(UNCERTAIN)]
    record = (was_uncertain.assign(recovered=lambda f: ~f.status_new.isin(UNCERTAIN))
              .groupby(["arm", "stage"]).agg(initially_uncertain=("origin", "size"),
                                             resolved=("recovered", "sum")).reset_index())
    record.to_csv(OUT / "recovered-alerts.csv", index=False)
    primary_windows = requested.loc[requested.arm.isin(PRIMARY), ["origin", "asset"]].drop_duplicates()
    scope = repairs.merge(primary_windows, on=["origin", "asset"], validate="one_to_one")
    p = {
        "requested": len(repairs),
        "admitted": int(repairs.accepted.sum()),
        "exact": int(repairs.has_first_trade.sum()),
        "primary_requested": len(scope),
        "primary_admitted": int(scope.accepted.sum()),
        "primary_exact": int(scope.has_first_trade.sum()),
        "archive_days": snapshots.status.value_counts().to_dict(),
    }
    (OUT / "recovery-totals.json").write_text(json.dumps(p, indent=2) + "\n")
    for folder in ("portal", "portal-minutes", "tardis", "ironflow"):
        archives = []
        for f in sorted((OUT / folder).glob("*.json")):
            if f.name == "catalog.json":
                continue
            receipt = json.loads(f.read_text())
            archives.extend(receipt if isinstance(receipt, list) else [receipt])
        if archives:
            pd.DataFrame(archives).to_csv(OUT / f"source-{folder}.csv", index=False)
    print("All requested buckets:", len(repairs), "accepted:", int(repairs.accepted.sum()),
          "exact crosses:", int(repairs.has_first_trade.sum()))
    print("Primary comparison buckets:", len(scope), "accepted:", int(scope.accepted.sum()),
          "exact crosses:", int(scope.has_first_trade.sum()))
    print("Archive day coverage:", snapshots.status.value_counts().to_dict())
    print(record[record.arm.isin(PRIMARY)].to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
