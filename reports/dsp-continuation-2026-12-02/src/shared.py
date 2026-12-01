from pathlib import Path
import hashlib,json,time,sqlite3
import numpy as np
from centrypto_research.data import Panel
from centrypto_research.protocol import ResearchLedger
ROOT=Path(__file__).resolve().parents[3]
DOC=Path(__file__).resolve().parents[1]
H=ROOT/'.runtime/dsp-v3'
Z=H/'zip-extension'
F=H/'forward-60d'
W=H/'continuation-20261202'
E=DOC/'evidence'
P=H/'five-minute-14'
STEP=300000
DAY=86400000
MIN=60000
Q=np.array([.5,.8,.95])
def read(path):return json.loads(Path(path).read_text())
def write(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(obj,indent=2,allow_nan=False,default=lambda v:v.item())+'\n'
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(data);tmp.replace(path)
def sha(f):return hashlib.file_digest(open(f,'rb'),'sha256').hexdigest()
def now():return time.time_ns()//1000000
def ro(f):
    db=sqlite3.connect('file:'+str(f)+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    return db
def splits():
    with np.load(P/'indices.npz') as z:return dict(z)
def mask(p,r,st):
    cut=read(P/'splits.json')['partitions'][st]['end_ms']
    return p.active[r]&p.target_mask[r,:,0]&(p.label_end[r,:,0]<cut)
def stage_day(loss,m,t):
    _,g=np.unique(t//DAY,return_inverse=True)
    n=np.bincount(g,weights=m.sum(1));return np.bincount(g,weights=np.where(m,loss,0.).sum(1))[n>0]/n[n>0]
def pin(y,q):return np.maximum((y[...,None]-q)*Q,(y[...,None]-q)*(Q-1)).mean(-1)
def register(name,protocol):
    target=E/(name+'-registration.json')
    if target.exists():
        row=read(target);assert row['payload']['configuration']==protocol;return row
    reg=ResearchLedger(H/'full-history/research-ledger.jsonl')
    matches=[r for r in reg.entries() if r['kind']=='registered_trial' and r['payload']['hypothesis']==name]
    if matches:
        row=matches[0];assert row['payload']['configuration']==protocol
    else:row=reg.register(name,protocol,sha(Z/'manifest.json'),.05)
    write(target,row);return row
def prior_forecasts(stage):
    with np.load(Z/'predictions/current'/f'{stage}.npz') as z:return dict(z)

