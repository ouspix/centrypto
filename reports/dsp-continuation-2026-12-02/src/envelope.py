"""Independent simulation calibration and validation of a finite-calendar statistic."""
from shared import *
from scipy.stats import beta
import pandas as pd
def generate(rng,n,model):
    noise=rng.standard_normal((n,97))
    rho={'iid':0,'ar60':.6,'ar85':.85,'ar95':.95,'heavy-week':.65,'negative-skew':.65,'positive-skew':.65}[model]
    if 'skew' in model:
        noise=np.expm1(.85*noise)-np.expm1(.85**2/2)
        noise/=np.sqrt((np.exp(.85**2)-1)*np.exp(.85**2))
        if model=='negative-skew':noise=-noise
    if model=='heavy-week':
        noise=rng.standard_t(4,noise.shape)/np.sqrt(2)
        noise*=np.repeat(rng.choice([.5,1.5],size=(n,14)),7,axis=1)[:,:97]/np.sqrt(1.25)
    for i in range(1,97):noise[:,i]=rho*noise[:,i-1]+np.sqrt(1-rho*rho)*noise[:,i]
    d=noise[:,-57:];return d.mean(1),d.std(1,ddof=1)
def main():
    models=['iid','ar60','ar85','ar95','heavy-week','negative-skew','positive-skew']
    alpha=min(.05/(k*(k+1))/4 for k in (18,19));crit=[];N=1000000;M=400000
    for i,name in enumerate(models):
        rng=np.random.default_rng(202612020+i);parts=[]
        for _ in range(N//5000):
            mu,sd=generate(rng,5000,name);parts.extend(abs(mu)/sd)
        crit.append(float(np.quantile(parts,1-alpha/4,method='higher')))
    cut=max(crit);result=[]
    for i,name in enumerate(models):
        rng=np.random.default_rng(202622020+i);counts=np.zeros(4,int);shifts=np.array([0.,.20,.50,1.0])
        for _ in range(M//5000):
            mu,sd=generate(rng,5000,name);counts+=((mu[:,None]+shifts)/sd[:,None]>cut).sum(0)
        for shift,ct in zip(shifts,counts):
            result.append(dict(generator=name,shift_daily_sd=shift,eligible=M,worlds=M,rejections=int(ct),rate=ct/M,upper95=beta.ppf(.95,ct+1,M-ct)))
    pd.DataFrame(result).to_csv(E/'envelope-validation.csv',index=False)
    write(E/'inference-rule.json',dict(statistic='57-day mean / sample daily standard deviation',critical=cut,calibration_worlds_per_generator=N,validation_worlds_per_generator=M,min_alpha=alpha,per_generator_critical=dict(zip(models,crit)),validated=all(r['upper95']<=alpha for r in result if r['shift_daily_sd']==0),scope='Only the explicitly simulated dependence class. Constant nonzero series or incomplete calendars ineligible. Upper and lower descriptive effects use mean plus/minus critical times daily SD.'))
if __name__=='__main__':main()

