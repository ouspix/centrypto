"""Fixed linear net-payoff control using causal economic terms and asset indicators."""
import numpy as np
from experiment import FOLDS, H, MIN, RUN, ar
from target_tools import digest, write_json

def ridge(fold,train,data,test,eval_data):
    end=FOLDS[fold][0]
    use=(train["t"]<end) & (train["t"]//MIN%10==0)
    terms=data[4][use].cpu().numpy()
    target=train["target"][use]
    mature=train["mask"][use] & (train["t"][use,None,None]+(H+1)*MIN<=end)
    future=eval_data[4].cpu().numpy()
    result=np.empty((*test["mask"].shape,2),np.float32)
    coefficients=[]
    for h in range(len(H)):
        for side in range(2):
            rows,coins=np.nonzero(mature[:,:,h]&np.isfinite(target[:,:,h,side]))
            code=np.eye(len(ar.COINS))
            values=np.column_stack([np.ones(len(rows)), terms[rows,coins],code[coins]])
            penalty=np.eye(values.shape[1])*20.
            penalty[0,0]=0
            beta=np.linalg.solve(values.T@values+penalty, values.T@target[rows,coins,h,side])
            result[:,:,h,side]=beta[0] + np.einsum("tcf,f->tc",future,beta[1:14]) + beta[14:]
            coefficients.append(dict(horizon=int(H[h]),side=side,n=len(rows),beta=beta.tolist()))
    path=RUN/(fold+"-ridge.npy")
    np.save(path,result)
    write_json(RUN/(fold+"-ridge.json"),dict(prediction=digest(path),penalty=20,coefficients=coefficients))
