"""Plot retained correct warnings against actual alert volume."""
from pathlib import Path

import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1]/".runtime/dsp-v3/warning-issuance"

LABELS={
    "network": ("Network joint score","#165e81","o"),
    "joint_tree": ("Joint tree","#b75334","s"),
    "incumbent": ("Incumbent","#757983","^"),
    "network_action": ("Network action score","#8263a0","D"),
    "random": ("Network, matched hash","#509382","x"),
}


def main():
    data=pd.read_csv(OUT/"outer-scorecard.csv")
    f=data[data.scope.eq("all")]
    fig,axes=plt.subplots(1,2,figsize=(11,4.9),sharex=True)
    for n,ax in zip((60,120),axes):
        for arm,(title,color,mark) in LABELS.items():
            source=f[f.arm.eq(arm if arm!="random" else "network")]
            sub=source[source.policy.isin(["forced","score" if arm!="random" else "matched_hash"])].sort_values("issued_pct")
            ax.plot(sub.issued_pct,sub[f"{n}_retained_lower"],label=title,color=color,marker=mark,lw=2,ms=5)
            if arm=="network":
                ax.fill_between(sub.issued_pct,sub[f"{n}_retained_lower"],sub[f"{n}_retained_upper"],color=color,alpha=.12)
        ax.set_title(f"At least {n} seconds of lead",loc="left",fontsize=13,pad=10)
        ax.set_xlim(17,103)
        ax.set_ylim(bottom=0)
        ax.grid(axis="y",color="#dddddd",linewidth=.7)
        ax.set_axisbelow(True)
        ax.spines[["top","right"]].set_visible(False)
        ax.set_xlabel("Warnings issued per 100 scheduled clocks")
    axes[0].set_ylabel("Correct signed warnings per 100 scheduled clocks")
    h,l=axes[0].get_legend_handles_labels()
    fig.legend(h,l,ncols=3,loc="lower center",bbox_to_anchor=(.5,.015),frameon=False)
    fig.suptitle("How many correct warnings survive when alert volume falls?",x=.08,ha="left",fontsize=16,y=.985)
    fig.text(.087,.84,"Shaded area shows the network’s range from verified to possible correct calls.",color="#555555",fontsize=9)
    fig.subplots_adjust(left=.085,right=.985,bottom=.22,top=.78,wspace=.27)
    fig.savefig(HERE/"evidence/retained-warnings.png",dpi=180,facecolor="white")
    plt.close(fig)


if __name__=="__main__":
    main()
