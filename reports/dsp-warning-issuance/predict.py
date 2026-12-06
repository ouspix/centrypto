"""Load saved weights, reproduce incumbent candidates, then prepare decision scores."""
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
import torch

from inputs import ARMS, DT, HERE, JOINT, CORRECTION, KEY, OUT, frame, groups, one, reference, schedule, DAY, hashed
from dataset import capacity, designs, lag_features
from models import WarningNet, choose, encode
from warning_data import OUT as SCALING, all_features, matrix
from pattern_features import anchor_metadata
from lead import native_truth, grade

SCORES = (*ARMS,"network_action","hash")
QUANTILES = (25,50,75)
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def network(x,f):
    norm = np.load(JOINT/"normalization.npz")
    z = encode(x,norm["mean"],norm["sd"],DEVICE)
    t, _, ix = groups(f)
    net = WarningNet(z.shape[1]).to(DEVICE)
    net.load_state_dict(torch.load(JOINT/"network.pt",map_location=DEVICE,weights_only=True))
    net.eval()
    coin = np.empty(len(f),np.float32)
    up = np.empty_like(coin)
    none = np.empty(len(ix),np.float32)
    with torch.inference_mode():
        for i in range(0,len(ix),256):
            row = torch.as_tensor(ix[i:i+256],device=DEVICE)
            valid = row>=0
            rank,_,side = net(z[row.clamp(min=0).long()],valid)
            p = rank.softmax(1)
            picked = row[valid].cpu().numpy()
            coin[picked] = p[:,:14][valid].cpu().numpy()
            up[picked] = side.sigmoid()[valid].cpu().numpy()
            none[i:i+len(row)] = p[:,14].cpu().numpy()
    return coin,up,pd.Series(none,index=t)


def restore():
    f = frame("outer")
    x = np.load(OUT/"outer-x.npy",mmap_mode="r")
    coin, up, none = network(x,f)
    saved_net = pd.read_parquet(JOINT/"net-scores.parquet")
    saved_trees = pd.read_parquet(JOINT/"tree-scores.parquet")
    pd.testing.assert_frame_equal(saved_net[KEY],f[KEY])
    pd.testing.assert_frame_equal(saved_trees[KEY],f[KEY])
    np.testing.assert_allclose(coin,saved_net.net_coin,rtol=0,atol=2e-6)
    np.testing.assert_allclose(up,saved_net.net_up,rtol=0,atol=2e-6)
    recovered = 1-saved_net.groupby("origin").net_coin.apply(lambda x: x.astype(float).sum())
    np.testing.assert_allclose(recovered,none.reindex(recovered.index),rtol=0,atol=2e-6)
    recovered.rename("no_action").to_frame().reset_index().to_parquet(OUT/"no-action.parquet",index=False)

    pick,side = joblib.load(JOINT/"trees.joblib")
    np.testing.assert_array_equal(pick.predict_proba(x)[:,1],saved_trees.tree_coin)
    np.testing.assert_array_equal(side.predict_proba(x)[:,1],saved_trees.tree_up)
    # The scaling study archived the incumbent's original predictions and fitting recipe.
    # No serialized incumbent is in its manifest. Recover its parameters from the same immutable fit.
    train = frame("train")
    known = train.target.ge(0).to_numpy()
    file = OUT/"incumbent.joblib"
    if file.exists():
        incumbent = joblib.load(file)
    else:
        incumbent = HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=31,min_samples_leaf=100,
                     early_stopping=False,random_state=7).fit(matrix("train","price")[known],train.target[known])
    np.testing.assert_array_equal(incumbent.predict_proba(matrix("outer","price"))[:,1],saved_trees.frozen_coin)
    if not file.exists():
        joblib.dump(incumbent,file,compress=3)
    from inputs import digest
    check = {
        "incumbent_recovered_sha256":digest(file),
        "candidate_rows":len(f),"common_clocks":len(none),"network_coin_max_abs":float(np.max(abs(coin-saved_net.net_coin))),
        "network_side_max_abs":float(np.max(abs(up-saved_net.net_up))),
        "none_max_abs":float(np.max(abs(recovered-none.reindex(recovered.index)))),
        "joint_and_side_trees_bitwise_equal":True,"incumbent_bitwise_equal":True,
    }
    (OUT/"checkpoint-verification.json").write_text(json.dumps(check,indent=2)+"\n")
    return incumbent,pick,side


def scores_for(tag,models):
    ref = reference()
    if tag=="outer":
        f = frame("outer")
        t = pd.read_parquet(JOINT/"tree-scores.parquet")
        n = pd.read_parquet(JOINT/"net-scores.parquet")
        return f, t.merge(n,on=KEY+["stage"],validate="one_to_one"), pd.read_parquet(OUT/"no-action.parquet").set_index("origin").no_action
    if tag=="tune":
        orig = frame("tune")
        take = orig.origin.isin(schedule(orig.origin//DAY))
        f = orig[take].reset_index(drop=True)
        price = matrix("tune","price")[take]
        x = np.load(OUT/"tune-x.npy",mmap_mode="r")[take]
    else:
        f = pd.read_parquet(OUT/"transfer-keys.parquet")
        panel,*_ = one.panel_and_labels()
        start,minutes,_ = capacity.replay.tape(panel)
        native = one.native_features(start,minutes)
        price = all_features(f,anchor_metadata(ref),start,minutes,native)[1]
        x = designs_from_prices(f,start,native,price)
    coin, up, none = network(x,f)
    incumbent, pick, side = models
    return f,f[KEY+["stage"]].assign(net_coin=coin,net_up=up,tree_coin=pick.predict_proba(x)[:,1],
                                    tree_up=side.predict_proba(x)[:,1],frozen_coin=incumbent.predict_proba(price)[:,1]),none


def designs_from_prices(f,t0,native,prices):
    log,_,ranges = native
    x = lag_features(t0,log,ranges,f)
    peers = []
    for v in x[:, :2].T:
        g = pd.Series(v).groupby(f.origin.to_numpy())
        count = g.transform("count").to_numpy() - np.isfinite(v)
        total = g.transform("sum").to_numpy() - np.nan_to_num(v)
        peers.append(np.divide(total,count,out=np.full_like(v,np.nan),where=count>0))
    return np.column_stack((prices,x,*peers)).astype("float32")


def calls(s,none):
    origins,_,ix = groups(s)
    result = []
    for arm, coin, side, joint, gate, fixed in (
        ("network","net_coin","net_up",True,"network",None),
        ("incumbent","frozen_coin","tree_up",False,"incumbent",None),
        ("joint_tree","tree_coin","tree_up",True,"joint_tree",None),
        ("network_action","net_coin","net_up",True,"network_action",None),
        ("network_with_tree_side","net_coin","tree_up",True,"network","network"),
        ("joint_tree_with_network_side","tree_coin","net_up",True,"joint_tree","joint_tree"),
        ("network_coin_only","net_coin","net_up",False,"network","network"),
        ("joint_tree_coin_only","tree_coin","tree_up",False,"joint_tree","joint_tree"),
    ):
        pc = s[coin].to_numpy()
        pu = s[side].to_numpy()
        if fixed and "with_" in arm:
            original_side = s["net_up" if fixed=="network" else "tree_up"].to_numpy()
            selected = choose(pc,original_side,ix,True)
        else:
            selected = choose(pc,pu,ix,joint)
        g = s.iloc[selected][KEY+["stage"]].reset_index(drop=True)
        g["arm"] = arm
        g["gate"] = gate
        g["pred_side"] = (pu[selected]>=.5).astype("int8")
        g["p_up"] = pu[selected]
        g["p_coin"] = pc[selected]
        g["raw"] = pc[selected]*np.maximum(pu[selected],1-pu[selected])
        g["p_none"] = none.reindex(origins).to_numpy()
        result.append(g)
    return pd.concat(result,ignore_index=True)


def logit(s):
    v=np.clip(np.asarray(s),1e-6,1-1e-6)
    return np.log(v/(1-v)).reshape(-1,1)


def apply_calibration(g,cal):
    g = g.copy()
    g["confidence"] = g.raw
    for arm,row in cal.items():
        use = g.arm.eq(arm)
        x = logit(g.loc[use,"raw"]).ravel()
        g.loc[use,"confidence"] = 1/(1+np.exp(-(row["intercept"]+row["slope"]*x)))
    use = g.arm.eq("network_action")
    g.loc[use,"confidence"] = 1-g.loc[use,"p_none"]
    return g


def april(f,s,none):
    g = calls(s,none)
    c,t = native_truth(f,reference().query("stage=='tune'"))
    labeled = grade(g,c,t)
    cal = {}
    for arm in ("incumbent","joint_tree"):
        k = labeled[labeled.arm.eq(arm)&(labeled.hit_60|~labeled.could_60)]
        fit = LogisticRegression(C=1,solver="lbfgs",max_iter=1000).fit(logit(k.raw),k.hit_60)
        cal[arm] = dict(intercept=float(fit.intercept_[0]),slope=float(fit.coef_[0,0]),
                        rows=len(k),correct=int(k.hit_60.sum()),empty=int(k.outcome.eq("empty").sum()),
                        too_soon=int(k.outcome.eq("too_soon").sum()))
    labeled = apply_calibration(labeled,cal)
    thresholds = []
    use = labeled[labeled.arm.isin(SCORES)]
    hashes = use[use.arm.eq("network")][["origin"]].assign(arm="hash")
    hashes["confidence"] = hashes.origin.map(clock_hash)
    base = pd.concat([use[["origin","arm","confidence"]],hashes],ignore_index=True)
    for arm,k in base.groupby("arm",sort=True):
        values = np.sort(k.confidence.to_numpy())[::-1]
        for q in QUANTILES:
            cutoff = values[int(np.ceil(len(values)*q/100))-1]
            thresholds.append(dict(arm=arm,target=q,cutoff=float(cutoff),
                                   april_scheduled=len(values),april_issued=int((values>=cutoff).sum()),
                                   tied_on_cutoff=int((values==cutoff).sum())))
    pd.DataFrame(thresholds).to_csv(OUT/"thresholds.csv",index=False,float_format="%.17g")
    (OUT/"calibration.json").write_text(json.dumps(cal,indent=2)+"\n")
    labeled.to_parquet(OUT/"april-ledger.parquet",index=False)


def clock_hash(t):
    return hashed(t,"centrypto-alert-gate-v1")/2**64


def main():
    torch.set_num_threads(4)
    torch.set_float32_matmul_precision("high")
    panel,*_ = one.panel_and_labels()
    start,minutes,_ = capacity.replay.tape(panel)
    log,_,ranges = one.native_features(start,minutes)
    for tag in ("outer","tune"):
        np.save(OUT/f"{tag}-x.npy",designs(tag,frame(tag),start,log,ranges))
    models = restore()
    april(*scores_for("tune",models))
    cal = json.loads((OUT/"calibration.json").read_text())
    for tag in ("outer","transfer"):
        f,s,n = scores_for(tag,models)
        f.to_parquet(OUT/f"{tag}-eligibility.parquet",index=False)
        s.to_parquet(OUT/f"{tag}-candidate-scores.parquet",index=False)
        apply_calibration(calls(s,n),cal).to_parquet(OUT/f"{tag}-calls.parquet",index=False)
    print("Frozen checkpoints reproduced. April gates and both clock panels' predictions saved.",flush=True)


if __name__=="__main__":
    main()
