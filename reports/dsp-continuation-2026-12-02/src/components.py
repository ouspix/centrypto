"""Point-in-time replay of the archived recurrent and tree feature contracts."""
from shared import *
import torch
from torch import nn
from torch.nn import functional as fn
from centrypto_research.factorial import rolling_sum
class FilteredGRU(nn.Module):
    def __init__(self,width):
        super().__init__()
        self.input=nn.Linear(width*3,24);self.gru=nn.GRU(24,32,batch_first=True)
        self.head=nn.Sequential(nn.Linear(64,48),nn.SiLU(),nn.Linear(48,6))
    def forward(self,views,active):
        x=torch.cat(views,-1).permute(0,2,1,3)
        b,a,t,f=x.shape
        h=self.gru(fn.silu(self.input(x.reshape(b*a,t,f))))[1][0].reshape(b,a,-1)
        m=active.float();pooled=(h*m[:,:,None]).sum(1)/m.sum(1,keepdim=True).clamp_min(1)
        z=self.head(torch.cat([h,pooled[:,None].expand_as(h)],-1)).float()
        return fn.softplus(z[:,:,3:]).cumsum(-1)
def features(p,stats):
    obs=p.observed;v=p.values
    x=np.where(obs,np.clip((v-stats['mean'])/stats['scale'],-10,10),0.).astype('float32')
    m=obs[:,:,1];ab=v[:,:,1]*10000.
    def avg(y,m,w,fallback=0,count=1):
        n=rolling_sum(m,w);return np.where(n>=count,rolling_sum(np.where(m,y,0),w)/np.maximum(n,1),fallback).astype('float32')
    vol=np.clip((avg(ab,m,12,stats['fallback_bps'],3)+avg(ab,m,72,stats['fallback_bps'],3))/2,1.,2000.).astype('float32')
    views=[np.concatenate([x,obs.astype('float32')],-1).astype('float16')]
    for w in (3,12):views.append(np.concatenate([avg(x,obs,w),rolling_sum(obs,w)/w],-1).astype('float16'))
    tab=[x,obs.astype('float32'),np.log(vol)[:,:,None]]
    for w in (3,12,72,288):
        for k in (0,1,2,5,8,12,13):tab.append(avg(x[:,:,k],obs[:,:,k],w)[:,:,None])
        tab.append((rolling_sum(m,w)/w).astype('float32')[:,:,None])
    for a in (0,1):
        for k in (0,1,8):tab.append(np.broadcast_to(x[:,a:a+1,k:k+1],(*vol.shape,1)))
    return views,vol,np.concatenate(tab,-1).astype('float16')
def recurrent(net,views,active,i):
    dev=next(net.parameters()).device
    with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
        frames=[torch.as_tensor(v[i-np.arange(11,-1,-1)*k],device=dev).float()[None] for k,v in zip((1,3,12),views)]
        return net([v.expand(192,-1,-1,-1).contiguous() for v in frames],torch.tensor(active[i:i+1].copy(),device=dev).expand(192,-1))[0].cpu().numpy()
def load_net():
    net=FilteredGRU(54).cuda();net.load_state_dict(torch.load(W/'frozen/gru.pt',weights_only=True));return net.eval()
def calibrate_hits(z,y):
    edges=np.quantile(z,np.arange(.1,1,.1));cat=np.searchsorted(edges,z)
    return edges,np.stack([(y[cat==j,None]<=np.arange(1,6)).mean(0) if np.any(cat==j) else (y[:,None]<=np.arange(1,6)).mean(0) for j in range(10)])
def hit_controls(scale,existing,cal):
    return [cal[n+'_cdf'][np.searchsorted(cal[n+'_edges'],x)] for n,x in [('vol',scale),('existing',existing/scale)]]

