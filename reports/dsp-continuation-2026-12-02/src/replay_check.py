"""Repeat numerical work in a new scratch directory, without writing to sealed runs or shared ledgers."""
import argparse,subprocess
from pathlib import Path
import shared
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('destination',type=Path);args=parser.parse_args()
    dst=args.destination.resolve();dst.mkdir(parents=True,exist_ok=False)
    source=shared.E
    shared.W=dst;shared.E=dst/'compact';shared.E.mkdir()
    for name in ('frozen','execution','pilot'):(dst/name).mkdir()
    def existing_registration(key,protocol):
        ent=shared.read(source/(key+'-registration.json'))
        assert ent['payload']['configuration']==protocol
        return ent
    shared.register=existing_registration
    import recover,execution,pilot,historical_checks,risk_policy,risk_v2
    recover.main();execution.main();historical_checks.main();risk_policy.historical();risk_v2.historical();pilot.run()
    import pandas as pd
    for name in ('execution-v2.csv','candle-repair-replay.csv','selected-size-diagnostics.csv','pilot-coverage.csv','pilot-scores.csv','pilot-paired.csv'):
        pd.testing.assert_frame_equal(pd.read_csv(source/name),pd.read_csv(shared.E/name),check_exact=False,atol=1e-8,rtol=1e-8)
    print('Independent replay reproduced six compact tables in',dst)
if __name__=='__main__':main()

