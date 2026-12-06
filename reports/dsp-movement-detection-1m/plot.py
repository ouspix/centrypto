"""Plot the measured cadence operating curves."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import pandas as pd

here=Path(__file__).resolve().parents[2]/".runtime/dsp-v3/movement-detection-1m"
f=pd.read_csv(here/"scorecard.csv").query("scope=='all'")
fig,ax=plt.subplots(figsize=(7.8,4.6),layout="constrained")
for arm,label,color,marker in (("minute","One-minute checkpoints","#006b70","o"),
                               ("five_minute","Five-minute checkpoints","#3159a8","s"),
                               ("multiscale_minute","One minute + multiscale","#925c24","D")):
    v=f[f.arm.eq(arm)].sort_values("rate")
    ax.plot(v.false_day,v.recall,marker=marker,label=label,lw=2,color=color)
    q=v[v.rate.eq(.10)]
    ax.scatter(q.false_day,q.recall,marker=marker,s=72,facecolor="white",edgecolor=color,lw=2,zorder=3)
ax.yaxis.set_major_formatter(PercentFormatter(1,decimals=1))
ax.set_ylim(bottom=0)
ax.grid(alpha=.22)
ax.set_axisbelow(True)
ax.spines[["top","right"]].set_visible(False)
ax.set_xlabel("Verified alarms without a reference crossing per UTC day")
ax.set_ylabel("Observed episodes warned at least 60 s early")
ax.set_title("How often should the detector check?",loc="left",fontweight="bold")
ax.legend(loc="upper left",frameon=False)
ax.annotate("Open markers show the same April alert quota",(.98,.04),xycoords="axes fraction",
            ha="right",color="#475569",fontsize=9)
fig.savefig(here/"minute-recall.png",dpi=180)
