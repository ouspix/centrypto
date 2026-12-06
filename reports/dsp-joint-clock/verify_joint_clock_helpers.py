"""Two-coin exact-clock race fixtures; sides are outcomes only."""
import pandas as pd
from dataset import MIN, PERIOD, races


def race_examples():
    t=100*PERIOD
    f=pd.DataFrame(dict(origin=[t,t],asset=[0,1],bucket0=[7,7],bucket1=[0,0]))
    def run(a,b):
        ref=pd.DataFrame([dict(origin=t,asset=k,possible_episode_start=True,first_hit_mask=1<<(ms//MIN),
            exact_cross=True,first_trade_hit_ms=t+ms,side=side,cross_lo=t+ms,cross_hi=t+ms,
            proved_episode_start=True,episode=k+1) for k,(ms,side) in enumerate(((a,"up"),(b,"down")))])
        return races(f,ref)[0].iloc[0]
    assert run(61000,61001).winner==0 and run(61000,61001).side==1
    assert run(60999,61001).winner==14
    assert run(61000,61000).winner==-1
    assert run(1000,70000).winner==14
    assert run(999,70000).winner==1
