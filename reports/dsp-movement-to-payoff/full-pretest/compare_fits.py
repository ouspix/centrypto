"""Publish the paired native-print account comparison for the two dense targets."""
import argparse
import pandas as pd

from dense_panel import ar, EVID, FUNDING_VALUATION, hashes


def compare():
    files = [EVID / (name+"-strict-accounts.csv") for name in ("full","submission")]
    rows = []
    for fit, path in zip(("filled trades","submitted orders"), files):
        table = pd.read_csv(path)
        keys = ["model","seed","period","reservation","scenario"]
        for key, g in table.groupby(keys):
            bounds = g.set_index("bound")
            lo, hi = bounds.loc["lower"], bounds.loc["upper"]
            counts = ["orders","exact","bounded","unknown","blocked","cancelled"]
            assert (lo[counts] == hi[counts]).all()
            assert lo.net <= hi.net + 1e-9
            rows.append(dict(training_target=fit, **dict(zip(keys,key)), **lo[counts].to_dict(),
                             known_net_low_usdc=lo.net, known_net_high_usdc=hi.net,
                             account_return_low_pct=lo.roi_pct, account_return_high_pct=hi.roi_pct,
                             cash_net_usdc=0., funding_valuation=FUNDING_VALUATION))
    out = EVID / "submission-comparison.csv"
    pd.DataFrame(rows).to_csv(out, index=False)
    ar.savej(EVID / "submission-comparison.json", dict(inputs=hashes(files), outputs=hashes([out])))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("submission",),default="submission")
    cli.parse_args()
    compare()
