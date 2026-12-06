"""Plot native price paths, effective barriers and decision-time evidence."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]/".runtime/dsp-v3/movement-precursors"
TITLES={
    "interior_early":"Pattern warning far inside the band",
    "near_early":"Near the old barrier, ahead of the reset-window move",
    "suppressed_frozen":"Ranked second, no warning for this contract",
    "false_alarm":"Warning with no reference crossing",
}

def main():
    f=pd.read_csv(ROOT/"example-native-candles.csv")
    notes={r["example"]:r for r in json.loads((ROOT/"example-notes.json").read_text())}
    fig,axes=plt.subplots(2,2,figsize=(11,6.8),layout="constrained")
    for kind,ax in zip(TITLES,axes.flat):
        if kind not in notes:
            ax.set_title(TITLES[kind],loc="left",fontweight="bold")
            ax.text(.5,.5,"No verified example",ha="center",va="center",transform=ax.transAxes)
            ax.set_axis_off()
            continue
        r=notes[kind]
        g=f[f.example.eq(kind)].sort_values("minute")
        t=g.minute.to_numpy()
        for col in ("upper_bp","lower_bp"):
            ax.stairs(g[col].to_numpy(),np.r_[t,t[-1]+1],color="#4f5c70",lw=1.25,linestyle="--",baseline=None)
        if "cross_lo" in r:
            ax.axvspan((r["cross_lo"]-r["origin"])/60000,(r["cross_hi"]+1-r["origin"])/60000,
                       color="#e99338",alpha=.22)
        for bar in g.itertuples():
            center=bar.minute+.5
            if not np.isfinite(bar.close_bp):
                ax.axvspan(bar.minute,bar.minute+1,alpha=.12,color="#758296")
                continue
            color="#006c70" if bar.close_bp>=bar.open_bp else "#a44745"
            ax.vlines(center,bar.low_bp,bar.high_bp,color=color,lw=1)
            ax.vlines(center,bar.open_bp,bar.close_bp,color=color,lw=4)
            if bar.open_bp == bar.close_bp:
                ax.hlines(bar.close_bp,center-.12,center+.12,color=color,lw=2)
        ax.axvline((r["decision"]-r["origin"])/60000,color="#3e61ab",lw=1.7)
        px=g.loc[g.minute.eq(-1),"close_bp"].iloc[0]
        ax.scatter(0,px,fc="white",ec="#3e61ab",zorder=8,s=26)
        ax.set_title(f"{r['coin']}  ·  {TITLES[kind]}",loc="left",fontweight="bold",fontsize=10)
        time=pd.to_datetime(r["origin"],unit="ms",utc=True)
        suffix=f"  ·  {r['next_coin']} got the alert" if r.get("next_coin") else ""
        ax.text(.015,.94,f"{time:%b %d %H:%M} UTC  ·  {r['displacement_at_decision']:.3f} barrier units displaced{suffix}",
                transform=ax.transAxes,va="top",fontsize=8,color="#475569")
        ax.set_xlim(-2,6)
        ax.set_xticks(range(-2,7))
        ax.margins(y=.16)
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.17)
        ax.set_axisbelow(True)
    fig.supxlabel("Minutes from the warning decision's origin")
    fig.supylabel("Log price change from the original anchor (bp)")
    handles=[Line2D([0],[0],color="#3e61ab",label="Decision"),
             Line2D([0],[0],color="#4f5c70",ls="--",label="Frozen barriers"),
             Line2D([0],[0],color="#e99338",alpha=.6,lw=6,label="First crossing interval")]
    axes[0,0].legend(handles=handles,loc="lower right",frameon=False,fontsize=8)
    fig.savefig(ROOT/"native-price-paths.png",dpi=180)


if __name__=="__main__":
    main()
