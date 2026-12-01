from shared import *
from datetime import datetime,timezone
def main():
    if (E/'commitment.json').exists():raise FileExistsError('Already committed')
    stamp=now();old=read(F/'protocol.json');clock='native-close-as-assumed; recorded feed receipt; shared upstream input cutoff origin+1s; output available after durable write'
    hashes={}
    for name in ('gru.pt','barrier.joblib','preprocessing.npz','calibration.npz'):
        f=W/'frozen'/name;hashes[str(f.relative_to(ROOT))]=sha(f)
    for name in ['shared','components','account','shadow','evaluate','risk_policy','inference','envelope','freeze']:
        f=DOC/'src'/(name+'.py');hashes[str(f.relative_to(ROOT))]=sha(f)
    for category,base in [('hashes',F/'frozen'),('software',F/'software')]:
        for name,h in old[category].items():
            f=base/name;assert sha(f)==h;hashes[str(f.relative_to(ROOT))]=h
    hashes[str((F/'protocol.json').relative_to(ROOT))]=sha(F/'protocol.json')
    for f in ('inference-rule.json','envelope-validation.csv','inference-validation.csv'):
        hashes[str((E/f).relative_to(ROOT))]=sha(E/f)
    schema=read(Z/'panel/panel.json');start=int(datetime(2026,12,3,tzinfo=timezone.utc).timestamp()*1000)
    assert stamp<start
    bundle=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    rule=read(E/'inference-rule.json')
    common=dict(freeze_started_ms=stamp,runin=(stamp//STEP+2)*STEP,start=start,end=start+57*DAY,settlement_grace_ms=3*DAY,deadline_ms=55000,
        bundle_digest=bundle,hashes=hashes,instruments=old['instruments'],features=schema['feature_names'],feature_schema_sha256=hashlib.sha256(json.dumps(schema['feature_names']).encode()).hexdigest(),clock_id=clock,
        training='Archived November 2025–March 2026 parameters. April calibration. May development. Both later periods exposed, filtered challenger selected after comparison.',
        capture='Every UTC five-minute boundary and fixed contract. Pending upstream or missing history -> attempt or abstention, deadline miss immutable. Require upstream issued bundle, verified source hashes, matching scale/schema and >=288 decision bars. No retrospective issuance. Actual end of first commit acknowledged in second transaction. Unacknowledged or late excluded.',
        outcomes='Exact native endpoint within 72h. Barrier additionally requires all five native minutes matching OHLCV of native 5m. Report observed/eligible and observed/all scheduled. Source mark time and actual read receipt tracked separately.',
        inference='57 complete equal-weight UTC day means, contracts pooled within date, 95% timely origins and >=95% of eligible and >=90% of all scheduled per coin required for each target. Main statistic mean/day SD. Independent null calibration over seven simulated generator families including persistent daily AR(.95); prefit critical '+str(rule['critical'])+'. Descriptive 3-day 19-block exact paired sign randomization, 524288 assignments. Raw test over-rejects under persistence and cannot promote. No block shopping, no interim success or calendar extension. Secondary controls/subgroups receive no alpha.',
        decision='Within the registered simulated class only, positive statistic exceeding critical with validation/coverage passes supports predictive replication, negative below minus critical indicates deterioration, all other outcomes inconclusive. Sensitivity to serial structure and low planted power must accompany any conclusion. Original .50 bp criterion failed. No new economic minimum is justified.',
        allocation='ResearchLedger alpha=.05/[k(k+1)], at most one quarter of trial budget used for a single fresh primary. Other arms, high-volatility, calibration, one-hour pilot and economic outcomes descriptive.')
    plan={**common,'questions':{
        'size':dict(primary='Daily mean absolute-return pinball loss existing minus fixed 75% existing +25% filtered recurrent; taus .50 .80 .95. Frozen input-adaptive existing gate, no updates to learned weights. Raw size in log-return bps.',controls='Existing, recent volatility, frozen April per-coin additive quantile correction scaled by recent volatility. Coverages and forecast levels/95–50 width. High-volatility at or above per-coin 75th fitting percentile.'),
        'timing':dict(primary='Daily cumulative Brier difference existing-scale April CDF minus reconstructed frozen tree across minutes 1..5. Keep original time origin and threshold (one trailing-volatility unit, either direction), next completed UTC minute is step one.',availability='Output acknowledged before minute one ends. The OHLC path cannot order first-minute touch vs issuance. Publish raw Brier on all complete paths and gate promotion on gain with positive credit clipped to zero for every first-minute touch. Negative credits retained. This conservative gain lower-bounds the raw gain; it cannot identify exact event latency. Never infer side from this outcome.',controls='April ten-bin existing-size/recent-scale CDF is primary comparator. April ten-bin recent-scale CDF secondary.'),
        'risk-use':dict(primary='Descriptive economic shadow. Existing signed median abs>14 bp fixes direction for every arm. Enter at full minute one open after issuance, close at fixed origin+5 min. Avoid hour settlements, $100 cap using last completed minute notional; no reusing future volume. Six arms: full-size existing research rule, existing-size signal, recent-volatility signal, candidate signal, matched constant exposure, cash.',sizing='For each signal reduce $100 to $50 when its q80 exceeds or equals its per-coin 75th percentile of active May forecasts. Constant fraction from May eligible directional signals. Common predecision screen at full size, at most 14 simultaneous capped sleeves ($1,400), no reinvestment. 14 bp modeled roundtrip component rates, actual turnover. Compare P&L, exposure, exposure-normalized P&L and turnover, peak exposure, daily downside, drawdown and total original-forecast q80 budget. Close-to-close size is neither excursion nor expected shortfall. No economic promotion.')}}
    for key,title in [('size','Future fixed filtered blend for five-minute absolute size v1'),('timing','Future either-direction cumulative barrier timing v1'),('risk-use','Future fixed-admission five-minute risk budgeting v1')]:
        row=register(key,{**common,'name':title,'question':plan['questions'][key]})
        assert row['payload']['trial_index']=={'size':18,'timing':19,'risk-use':20}[key]
    assert now()<min(plan['runin'],start)
    plan['sealed_ms']=now();write(E/'commitment.json',plan)
if __name__=='__main__':main()

