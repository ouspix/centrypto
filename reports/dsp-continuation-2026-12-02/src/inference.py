"""Exact three-day block sign randomization, plus shared-shock null and power diagnostics."""
from shared import *
from scipy.stats import beta
import pandas as pd
def signs(n):return 1.-2.*((np.arange(2**n)[:,None]>>np.arange(n))&1)
def exact_p(v):
    v=np.asarray(v,dtype=float);assert len(v)==57
    b=v.reshape(19,3).mean(1);a=signs(9)@b[:9];z=np.sort(signs(10)@b[9:])
    return (len(z)-np.searchsorted(z,b.sum()-a-1e-12)).sum()/2**19
def sim_ps(blocks):
    # At small alpha, only the upper critical-count order statistics are needed.
    # This computes the exact number of sign vectors as good as the observed sum,
    # stopping once rejection at the largest budget is impossible.
    values=np.asarray(blocks);pos=np.sort(abs(values),1);loss=np.maximum(-values,0).sum(1)
    left=signs(9);right=signs(10);out=[]
    for chunk in np.array_split(np.arange(len(values)),max(1,len(values)//200)):
        # at least 2^k favorable flips if first k absolute weights sum below loss
        fast=(np.cumsum(pos[chunk,:6],axis=1)[:,-1]<=loss[chunk])
        pp=np.ones(len(chunk));keep=~fast
        for dx in np.flatnonzero(keep):
            x=values[chunk[dx]];s=left@x[:9];t=np.sort(right@x[9:]);pp[dx]=(1024-np.searchsorted(t,x.sum()-s-1e-12)).sum()/2**19
        out.extend(pp)
    return np.array(out)
def validate():
    # 19 three-day blocks give 524,288 exact assignments. Marginal models share one market shock across contracts each day.
    N=120000;budgets={k:.05/(k*(k+1))/4 for k in (18,19)}
    rng=np.random.default_rng(20261202);res=[]
    for name,rho,skew in [('iid',0,False),('ar60',.6,False),('ar85',.85,False),('skew-volatility-clusters',.65,True)]:
        for shift in (0.,.20,.50):
            counts={k:0 for k in budgets}
            for start in range(0,N,2000):
                size=min(2000,N-start);eps=rng.standard_normal((size,87))
                if skew:eps=(np.exp(.85*eps)-np.exp(.85**2/2))/np.sqrt((np.exp(.85**2)-1)*np.exp(.85**2))
                for i in range(1,87):eps[:,i]=rho*eps[:,i-1]+np.sqrt(1-rho*rho)*eps[:,i]
                ps=sim_ps((eps[:,30:]+shift).reshape(size,19,3).mean(2))
                for k,alpha in budgets.items():counts[k]+=int((ps<=alpha).sum())
            for k,ct in counts.items():
                res.append(dict(generator=name,mean_shift_daily_sd=shift,ledger_trial=k,allocated_alpha=budgets[k],worlds=N,eligible=N,rejections=ct,rate=ct/N,upper95=beta.ppf(.95,ct+1,N-ct) if ct<N else 1))
            pd.DataFrame(res).to_csv(E/'inference-validation.csv',index=False)
if __name__=='__main__':validate()

