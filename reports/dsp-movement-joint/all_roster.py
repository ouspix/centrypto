"""Supplementary race with every active contract eligible to beat an issued pick."""
import numpy as np
import pandas as pd
from dataset import CLOCK, OUT, STAGES, audit, frame, one, races, reference, revised_catalog


def main():
    panel, *_ = one.panel_and_labels()
    f = frame("outer")[["origin","stage"]].drop_duplicates()
    full = f.merge(pd.DataFrame({"asset": np.arange(14, dtype="int8")}),how="cross")
    ref = reference()
    ref = revised_catalog(ref[ref.stage.isin(STAGES)], pd.read_csv(CLOCK/"recovery-ledger.csv"))
    # audit already masks inactive buckets individually, including activation at the next anchor.
    parts = []
    for stage, group in full.groupby("stage"):
        parts.append(group.join(audit(group,ref[ref.stage.eq(stage)],panel,stage)))
    full = pd.concat(parts,ignore_index=True)
    truth, possible = races(full, ref)
    truth.to_parquet(OUT/"roster-races.parquet",index=False)
    possible.to_parquet(OUT/"roster-possible.parquet",index=False)


if __name__=="__main__":
    main()
