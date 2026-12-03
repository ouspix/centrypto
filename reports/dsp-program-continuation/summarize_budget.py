"""Compute accepted fit counts and timing, retaining all prior attempts in the ledger."""
import json
import pandas as pd
from common import OUT,HERE,dump

LOG=HERE/"experiments.jsonl"
def run():
    f=pd.DataFrame(json.loads(l) for l in LOG.read_text().splitlines())
    rows=[]
    for group in ("LADDER","MODALITIES","REPRESENTATION","RV_PSEUDOMARKET","RV_HELDOUT_GROUPS",
                  "POOLING_LINEAR_CONTROL","RV_FIXED_RISK_USE","RV_HAR_STYLE_BENCHMARK"):
        tail=f.loc[(f.experiment==group)&(f.state=="completed")]
        if len(tail):
            row=tail.iloc[-1]
            rows.append(dict(experiment=group,seconds=row.seconds,cpu_seconds=row.cpu_seconds,
                             peak_rss_gib=float(row.peak_process_rss_kib)/1048576))
    dump(HERE/"evidence/budget.json",dict(executed=rows,
        ladder=dict(stage_target_cells=49,trees=147,ridge=49),modality_trees=119,
        representation_outer=70,representation_development=2,transport_trees=84,har_ridge=7,
        pseudo_world_rv_trees=168,additional_local_or_pooled_ridge=105,
        total_attempt_events=len(f),by_state=f.state.value_counts().to_dict(),
        note="Training durations in the attempt ledger are wall and summed process CPU. Independent stages overlapped on the CPU. Cancelled or incorrect preliminary stages remain recorded."))
if __name__=="__main__":
    run()
