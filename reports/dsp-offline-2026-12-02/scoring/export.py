"""Export compact descriptive score tables after independent verification."""
import argparse
import json
from pathlib import Path
import pandas as pd


def export(source, output):
    results=pd.read_csv(source/"scores.csv")
    all_result=results[results.group=="all"].copy()
    primary=results[(results.challenger=="adjusted")&(results.control=="prior")].copy()
    primary=primary[primary.group.isin(["fold","coin","high_vol"])]
    daily=pd.read_csv(source/"daily.csv")
    gains=daily.pivot(index="day",columns=["subset","score","challenger","control"],values="gain")
    gains.columns=["gain_"+"_".join(x) for x in gains.columns]
    ns=daily.pivot_table(index="day",columns=["subset","score"],values="n",aggfunc="first")
    ns.columns=["count_"+"_".join(x) for x in ns.columns]
    overall_coverage=pd.read_csv(source/"coverage.csv")
    countcols=[col for col in overall_coverage if col not in ("day","coin","fold")]
    volatility=pd.read_csv(source/"coverage_by_volatility.csv").groupby("volatility_group")[countcols].sum().reset_index()
    calibration=pd.read_csv(source/"calibration.csv")
    reliability=pd.read_csv(source/"reliability.csv")
    for name,frame in (("comparisons",all_result),("primary_by_fold_coin_vol",primary),
                       ("paired_daily",ns.join(gains).reset_index()),
                       ("coverage_by_coin",overall_coverage.groupby("coin")[countcols].sum().reset_index()),
                       ("coverage_by_fold",overall_coverage.groupby("fold")[countcols].sum().reset_index()),
                       ("coverage_by_volatility",volatility),
                       ("uncertainty",pd.read_csv(source/"uncertainty.csv")),
                       ("missing_bounds",pd.read_csv(source/"missing_bounds.csv")),
                       ("concentration",pd.read_csv(source/"concentration.csv")),
                       ("leave_one_coin_out",pd.read_csv(source/"leave_one_coin_out.csv")),
                       ("calibration",calibration[calibration.group=="all"]),
                       ("reliability",reliability[reliability.group=="all"])):
        frame.to_csv(output/(name+".csv"),index=False,float_format="%.12g")
    brief=json.loads((source/"independent-check.json").read_text())
    brief["outcomes"]=json.loads((source/"receipt.json").read_text())["counts"]
    (output/"verification.json").write_text(json.dumps(brief,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime",type=Path)
    parser.add_argument("report",type=Path)
    opt=parser.parse_args()
    export(opt.runtime,opt.report)
