"""Render the historical operating curve from the recorded scorecard."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import pandas as pd
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / ".runtime/dsp-v3/movement-detection"

COLORS={"timing":"#006c70","incumbent":"#3159a8","recent":"#99561b"}
LABELS={"timing":"Timing tree","incumbent":"Calibrated incumbent","recent":"Recent volatility"}


def main():
    s=pd.read_csv(OUT/"warning-scorecard.csv").query(
        "comparison=='frozen' and scope=='all' and delay_minutes==0")
    plt.rcParams.update({"font.family":"DejaVu Sans","axes.spines.top":False,
                         "axes.spines.right":False,"axes.labelsize":11})
    fig,ax=plt.subplots(figsize=(8,4.7),layout="constrained")
    for arm in COLORS:
        v=s[s.arm.eq(arm)].sort_values("rate")
        ax.plot(v.false_per_day,v.recall,color=COLORS[arm],label=LABELS[arm],lw=2,marker="o",ms=4)
        main=v[v.rate.eq(.10)].iloc[0]
        ax.scatter(main.false_per_day,main.recall,s=68,facecolor="white",edgecolor=COLORS[arm],lw=2,zorder=6)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.set_ylim(bottom=0)
    ax.set_xlabel("Verified no-crossing warnings per UTC day")
    ax.set_ylabel("Observed episodes warned at least 60 s early")
    ax.set_title("Early warning for distinct Hyperliquid moves",loc="left",fontweight="bold",pad=16)
    ax.grid(axis="both",alpha=.20)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left",frameon=False)
    ax.annotate("Open circles mark the primary 10% April budget",xy=(.99,.04),xycoords="axes fraction",
                ha="right",color="#475569",fontsize=9)
    fig.savefig(OUT/"recall-vs-false-alarms.png",dpi=180)
    plt.close(fig)


if __name__=="__main__":
    main()
