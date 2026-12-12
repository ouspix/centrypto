"""Independently reproduce the supplied 48-row audit and stress the frozen threshold."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from experiment import EVID,ROOT,RUN
from target_tools import digest,write_json

def main(folder):
    script=folder/"replay.py"
    out=RUN/"reproduced"
    subprocess.run([sys.executable,str(script),"--repo",str(ROOT),"--out",str(out)],check=True)
    spec=importlib.util.spec_from_file_location("attached_replay",script)
    audit=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    paths={}
    for path in sorted((folder/"results").glob("*.csv")):
        mirror=out/path.name
        assert digest(mirror)==digest(path),path
        paths[path.name]=digest(path)
        # Keep compact audit outputs and their provenance with the follow-up.
        (EVID/("audit-"+path.name)).write_bytes(mirror.read_bytes().replace(b"\r\n",b"\n"))
    write_json(EVID/"audit-reproduction.json",dict(zip_sha256="ee0aba930f801c7b966ab3ac03eb9dd9896467b82904bdd22eaf289cbb21c5ca",
        script_sha256=digest(script),input_commit=audit.SHA,rows_reconciled=48,outputs=paths))
    rows=audit.read(argparse.Namespace(repo=ROOT,evidence=None),"recovered-status.csv")
    results=[]
    for arm in ("J0","J1"):
        q=[r for r in rows if r["model"]==arm and r["period"]=="late" and r["seed"]=="17"]
        for slip in (2.5,5.):
            r={}
            for hurdle in (0,5):
                submitted,x=audit.replay(q,hurdle,slip,0)
                all_days=audit.by_day(x)
                large=sorted(all_days,key=lambda d:all_days[d][0],reverse=True)[:2]
                net=audit.total(x)
                left=net-sum((all_days[d] for d in large),start=np.zeros(2))
                r[hurdle]=dict(arm=arm,slippage=slip,hurdle=hurdle,submitted=submitted,tickets=len(x),
                    net_low=net[0],net_high=net[1],top_days="|".join(map(str,large)),
                    after_top_one_low=net[0]-all_days[large[0]][0],
                    after_top_one_high=net[1]-all_days[large[0]][1],
                    after_top_two_low=left[0],after_top_two_high=left[1])
            rng=np.random.default_rng(92173+17+100*2)
            sims=[audit.total(audit.replay([q[j] for j in np.sort(rng.choice(len(q),r[5]["submitted"],replace=False))],
                                           0,slip,0)[1]) for _ in range(64)]
            lo,hi=np.asarray(sims).T
            results.extend([r[0],r[5]|dict(thin_mean_low=lo.mean(),thin_mean_high=hi.mean(),
                thin_p95_upper=np.quantile(hi,.95),thin_at_least_filtered_low=int((hi>=r[5]["net_low"]).sum()))])
    pd.DataFrame(results).to_csv(EVID/"audit-stress.csv",index=False)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder",type=Path,default=RUN/"centrypto-audit")
    main(cli.parse_args().folder)
