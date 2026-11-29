"""Rebuild gate forecasts and verify the saved entry decisions of every replay arm."""

import gzip
import json
from pathlib import Path

import numpy as np

from run import (Dataset, HERE, Inputs, MODES, PRIOR, SEEDS, WINDOWS,
                 file_hash, iso, load, load_model, save_json, scores, torch)
from payoff_models import Exits, Value


def verify_all():
    data = Dataset()
    inputs = Inputs(data)
    checked = {}
    for stage, (_,begin,stop,_) in WINDOWS.items():
        j=load(HERE/f"{stage}.json")
        digest=j["provenance"]["checkpoint_sha256"]
        if stage == "final":
            value,exits,scale=load_model("ordered-neural",digest)
        else:
            checkpoint=HERE/j["provenance"]["checkpoint"]
            assert file_hash(checkpoint)==digest
            fitted=torch.load(checkpoint,map_location="cpu",weights_only=False)
            assert fitted["cutoff"]==iso(begin)
            value,exits,scale=Value(True).eval(),Exits(True,False).eval(),fitted["scale"]
            value.load_state_dict(fitted["value"])
        schedule,_,q=scores(inputs,data.span(begin,stop),value,exits,scale)
        assert len(q)==j["eligible_decisions"]
        gate=q[:,1].min(axis=1)>0
        assert gate.sum()==j["positive_short_decisions"]
        random_calibration=j["random_calibration"]["tested_probabilities"]
        masks={"gate":gate, "constant":np.ones(len(gate), dtype=bool)}
        for seed in SEEDS:
            draws=np.random.default_rng(seed).random(len(gate))
            masks.update({f"{group}-{seed}":draws < p for group,p in random_calibration.items()})
        for arm, selectors in masks.items():
            assert all(selectors.sum()==j["books"][arm][mode]["admission_mask_count"] for mode,_ in MODES)
        lookup={(int(t),int(a)):i for i,(t,a) in enumerate(zip(schedule.at,schedule.asset,strict=True))}
        source=HERE/f"{stage}-trades.jsonl.gz"
        assert file_hash(source)==j["ledger_sha256"]
        count=0
        with gzip.open(source,"rt",encoding="utf-8") as stream:
            for line in stream:
                trade=json.loads(line)
                i=lookup[trade["decision"],trade["asset"]]
                assert masks[trade["arm"]][i] and trade["sign"]<0
                count+=1
        ledger=HERE/f"{stage}-short-forecasts.npz"
        np.savez_compressed(ledger, decision_ms=schedule.at, asset_index=schedule.asset,
                            base=q[:,1,0], stress=q[:,1,1], gate=gate)
        checked[stage]=dict(opportunities=len(gate), positive_shorts=int(gate.sum()),
                            verified_entries=count,opportunity_ledger_sha256=file_hash(ledger))
    save_json(HERE/"admission-verification.json", checked)
    print(checked,flush=True)


if __name__=="__main__":
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    verify_all()
