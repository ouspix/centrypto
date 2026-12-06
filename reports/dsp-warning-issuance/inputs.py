"""Use archived source vintages and the frozen model artifacts."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent/"dsp-joint-clock"))
from plan import CLOCK, JOINT, OUT as CORRECTION, starting
from dataset import KEY, MIN, PERIOD, STAGES, frame, groups, one, revised_catalog
from study_common import DAY, OUT as PRECURSOR, reference, audit
from pattern_score import schedule

OUT = JOINT.parent/"warning-issuance"
ARMS = ("network", "incumbent", "joint_tree")
LEADS = (60, 90, 120, 180)
ARCHIVES = ("dsp-movement-joint", "dsp-joint-clock", "dsp-movement-scaling", "dsp-movement-precursors")
REQUIRED = {
    "dsp-movement-joint": (JOINT, ["network.pt","normalization.npz","trees.joblib","net-scores.parquet",
                                 "tree-scores.parquet","outer-races.parquet","tune-races.parquet","alerts.parquet"]),
    "dsp-joint-clock": (CORRECTION, ["final-window-ledger.parquet","clock-ledger.parquet",
                                    "frozen-alert-replay.parquet","target-alerts.csv"]),
}
DT = 1000


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(study):
    return json.loads((HERE.parent/study/"ARTIFACTS.json").read_text())


def verify(archives=False):
    OUT.mkdir(exist_ok=True,parents=True)
    saved = json.loads((HERE.parent/"dsp-movement-joint/evidence/input-hashes.json").read_text())
    for study,(folder,names) in REQUIRED.items():
        expected = manifest(study)["members"]
        for file in names:
            key = str((folder/file).relative_to(ROOT))
            saved[key] = expected[key]["sha256"]
    for study in ARCHIVES:
        register = manifest(study)
        name = register.get("archive_wsl",register.get("archive"))
        if archives and name:
            assert digest(Path(name)) == register["archive_sha256"], name
            saved[name] = register["archive_sha256"]
    for name,value in saved.items():
        assert digest(ROOT/name) == value, name
    (OUT/("archive-hashes.json" if archives else "input-hashes.json")).write_text(json.dumps(saved,indent=2)+"\n")
    print(f"Verified {len(saved)} frozen input digests.",flush=True)


def corrected():
    return revised_catalog(starting(),pd.read_parquet(CORRECTION/"final-window-ledger.parquet"))


def hashed(value, salt):
    return int.from_bytes(hashlib.sha256(f"{salt}:{value}".encode()).digest()[:8],"big")


def transfer_plan():
    actual = np.sort(frame("outer").origin.unique())
    rows = []
    for stage in STAGES:
        source = PRECURSOR/f"predictions-{stage}.parquet"
        cols = KEY+["stage","offset"]
        f = pd.read_parquet(source, columns=cols)
        t = np.sort(f.origin.unique())
        parent = t//PERIOD*PERIOD
        lo,hi = parent-PERIOD,parent+2*PERIOD
        p = np.searchsorted(actual+PERIOD,lo,side="right")
        keep = (p == len(actual)) | (actual[np.minimum(p,len(actual)-1)]+DT >= hi)
        clocks = pd.DataFrame(dict(origin=t[keep],day=t[keep]//DAY))
        for day,g in clocks.groupby("day"):
            ranked = sorted(g.origin,key=lambda t: hashed(t,"centrypto-transfer-warning-v1"))
            chosen = []
            for t in ranked:
                if all(abs(t-k)>=PERIOD for k in chosen):
                    chosen.append(t)
                if len(chosen)==8:
                    break
            rows.append(f[f.origin.isin(chosen)])
    f = pd.concat(rows,ignore_index=True).sort_values(KEY)
    assert not f.duplicated(KEY).any()
    f.to_parquet(OUT/"transfer-keys.parquet",index=False)
    print(f"Transfer plan has {f.origin.nunique():,} independent clocks and {len(f):,} eligible contract rows.",flush=True)


if __name__=="__main__":
    verify(archives="--archives" in sys.argv)
    transfer_plan()
