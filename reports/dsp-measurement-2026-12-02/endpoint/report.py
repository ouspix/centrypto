"""Read-only trial 18/19 reporting overlay. Real operation uses the actual UTC clock."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isclose, isfinite
import os
from pathlib import Path
import sqlite3
from statistics import mean, stdev
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "reports/dsp-continuation-2026-12-02"
LIVE = ROOT / ".runtime/dsp-v3/continuation-20261202"
VERSION = "endpoint-overlay-v1"
COMMITMENT_SHA256 = "ea87ab14c2a20a2deb333532214f1d437c704aa2be89b07065ee9e248196cb03"
DAY = 86_400_000
STEP = 300_000
TAUS = (.5, .8, .95)
SIZE_ARMS = ("candidate", "existing", "recent", "recalibration")
PATH_ARMS = ("barrier", "barrier_existing", "barrier_vol")
COMPARISONS = {
    "size_existing": ("size", "registered primary"),
    "size_recent": ("size", "descriptive secondary"),
    "size_recalibration": ("size", "descriptive secondary"),
    "timing_clipped": ("timing", "registered primary lower bound"),
    "timing_raw": ("timing", "descriptive raw gain against existing-size CDF"),
    "timing_recent": ("timing", "descriptive raw gain against volatility-only CDF"),
}


def read(path):
    return json.loads(path.read_text())


def digest(path):
    with path.open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def utc_date(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def fixed_schedule(plan):
    if plan['end'] - plan['start'] != 57 * DAY or plan['start'] % DAY:
        raise ValueError("Expected registered 57-day UTC calendar")
    return range(plan['start'], plan['end'], STEP)


def pinball(actual, quantiles):
    if len(quantiles) != 3 or not all(isfinite(x) for x in (actual, *quantiles)):
        raise ValueError("Invalid size observation")
    losses = []
    for q, tau in zip(quantiles, TAUS):
        residual = actual - q
        losses.append(max(tau * residual, (tau - 1) * residual))
    return sum(losses) / len(losses)


def brier(hit, forecast):
    if len(forecast) != 5 or hit not in (1, 2, 3, 4, 5, 6) or not all(0 <= p <= 1 for p in forecast):
        raise ValueError("Invalid cumulative Brier observation")
    return sum(((hit <= minute) - p) ** 2 for minute, p in enumerate(forecast, 1)) / 5


def timing_gain(raw_gain, first_minute):
    return min(raw_gain, 0.) if first_minute else raw_gain


def timing_interpretation(original_status, raw_mean):
    if original_status == 'loss of predictive accuracy':
        corrected = 'failed conservative delivery-timing criterion'
    elif original_status is None:
        corrected = 'inconclusive coverage or calendar'
    else:
        corrected = original_status
    direction = 'unavailable' if raw_mean is None else (
        'lower candidate Brier loss' if raw_mean > 0 else
        'higher candidate Brier loss' if raw_mean < 0 else 'equal mean Brier loss')
    return dict(corrected_status=corrected, raw_descriptive_direction=direction,
                raw_deterioration_inference='No registered test of raw deterioration.',
                explanation='First-minute clipping removes positive credit and retains negative credit. '
                            'The resulting paired daily mean lower-bounds the raw paired daily mean.')


def summarize(vector, critical):
    observed = [v for v in vector if v is not None]
    m = mean(observed) if observed else None
    sd = stdev(observed) if len(observed) >= 2 else None
    complete = len(observed) == 57
    return dict(daily_gains=vector, scored_days=len(observed), observed_days_mean=m,
                observed_days_sample_sd=sd, mean=m if complete else None, sample_daily_sd=sd if complete else None,
                mean_over_sample_daily_sd=m / sd if complete and sd and sd > 0 else None,
                critical=critical, critical_times_daily_sd=critical * sd if complete else None)


def base_report(plan, at, rule):
    origins = fixed_schedule(plan)
    days = [utc_date(origins[i]) for i in range(0, len(origins), 288)]
    due = plan['end'] + plan['settlement_grace_ms'] + STEP
    return dict(version=VERSION, asof_ms=at, endpoint_ms=due, study_start=plan['start'],
                end_exclusive=plan['end'], dates_utc=days,
                original_study_scope='Only trials 18 and 19. Original December 2 study has a separate ledger and endpoint.',
                gain_sign='Comparator loss minus candidate loss; positive means lower candidate loss.',
                weighting='Pool paired contracts/origins within UTC date, then give each scored UTC date equal weight. Missing dates are null.',
                margin_interpretation='Critical times sample daily SD is a descriptive reference in score units. '
                    'It is neither a standard error nor a generally valid confidence bound.',
                inference_scope=rule['scope'],
                limits='Simulations of seven specified processes do not establish validity under arbitrary serial dependence, '
                    'regime shifts, or outcome-dependent outages. An inconclusive gate does not establish absence of effect.',
                usefulness='The original historical 0.50 bp criterion failed. No new decision-utility margin was registered.',
                economic='Economic risk-use comparisons are separate descriptive studies. Score differences are not trading returns.')


def empty_comparisons(critical):
    return {name: dict(target=target, role=role, units='pinball loss in log-return bp' if target == 'size' else 'Brier score',
                       uses_registered_gate=name in ('size_existing', 'timing_clipped'),
                       **summarize([None] * 57, critical)) for name, (target, role) in COMPARISONS.items()}


def calendar_and_ack(db, plan, days):
    expected = fixed_schedule(plan)
    rows = db.execute("""SELECT s.origin,a.available FROM schedule s LEFT JOIN availability a USING(origin)
                         WHERE s.phase='study' ORDER BY s.origin""")
    seen, timely = Counter(), Counter()
    ack = set()
    for origin, available in rows:
        if origin not in expected:
            raise ValueError("Study schedule contains an off-calendar origin")
        d = (origin - plan['start']) // DAY
        seen[d] += 1
        if available is not None and available < origin + plan['deadline_ms']:
            ack.add(origin)
            timely[d] += 1
    return [dict(date_utc=date, scheduled=288, recorded_schedule=seen[d], on_time_origins=timely[d],
                 absent_schedule=288-seen[d], without_on_time_ack=seen[d]-timely[d]) for d, date in enumerate(days)], ack


def collect(db, plan, days):
    calendar, ack = calendar_and_ack(db, plan, days)
    counts = {(d, coin): Counter() for d in range(57) for coin in plan['instruments']}
    sums = [Counter() for _ in days]
    row_sql = """SELECT f.origin,f.coin,f.payload,l.payload,e.payload
                 FROM forecasts f JOIN schedule s USING(origin)
                 LEFT JOIN labels l USING(origin,coin)
                 LEFT JOIN evidence e ON e.origin=f.origin AND e.coin=f.coin AND e.kind='partial_endpoint'
                 WHERE s.phase='study' ORDER BY f.origin,f.coin"""
    for origin, coin, payload, full, partial in db.execute(row_sql):
        if origin not in ack:
            continue
        d = (origin - plan['start']) // DAY
        c, vals = counts[d, coin], sums[d]
        f = json.loads(payload)
        c['forecast_rows'] += 1
        if not f['eligible']:
            continue
        c['eligible'] += 1
        if not (full or partial):
            continue
        y = json.loads(full or partial)
        c['size'] += 1
        c['partial_only'] += int(not full)
        vals['size_n'] += 1
        actual = y['actual']
        scores = {arm: pinball(actual, f[arm]) for arm in SIZE_ARMS}
        for arm in SIZE_ARMS:
            quantiles = f[arm]
            vals['loss_' + arm] += scores[arm]
            for i, quantile in enumerate((50, 80, 95)):
                vals[f'{arm}_coverage{quantile}'] += int(actual <= quantiles[i])
                vals[f'{arm}_level{quantile}'] += quantiles[i]
            vals[arm + '_width95_50'] += quantiles[2] - quantiles[0]
            if arm != 'candidate':
                vals['size_' + arm] += scores[arm] - scores['candidate']
        if not y['path_valid']:
            continue
        c['timing'] += 1
        vals['timing_n'] += 1
        first = y['hit'] == 1
        c['first_minute_hits'] += first
        scores = {arm: brier(y['hit'], f[arm]) for arm in PATH_ARMS}
        for arm in PATH_ARMS:
            vals['loss_' + arm] += scores[arm]
        raw = scores['barrier_existing'] - scores['barrier']
        vals['timing_raw'] += raw
        vals['timing_clipped'] += timing_gain(raw, first)
        vals['timing_recent'] += scores['barrier_vol'] - scores['barrier']
    return calendar, counts, sums


def coverage_details(plan, calendar, counts):
    detail, by_coin = [], {coin: Counter() for coin in plan['instruments']}
    for (d, coin), c in counts.items():
        row = dict(date_utc=calendar[d]['date_utc'], instrument=coin, scheduled=288,
                   registered_schedule=calendar[d]['recorded_schedule'], on_time_origins=calendar[d]['on_time_origins'],
                   unissued_or_late_or_unacknowledged=288-calendar[d]['on_time_origins'],
                   missing_forecast_on_time=calendar[d]['on_time_origins']-c['forecast_rows'],
                   ineligible=c['forecast_rows']-c['eligible'], eligible=c['eligible'],
                   size_scored=c['size'], timing_scored=c['timing'], missing_size=c['eligible']-c['size'],
                   missing_complete_path=c['eligible']-c['timing'], partial_endpoint_only=c['partial_only'],
                   first_minute_hits=c['first_minute_hits'])
        detail.append(row)
        by_coin[coin].update({k: row[k] for k in ('scheduled', 'registered_schedule', 'eligible', 'size_scored', 'timing_scored')})
    return detail, by_coin


def gate_reasons(target, summary, calendar, by_coin, validated):
    reasons = []
    expected = 57 * 288
    if sum(r['recorded_schedule'] for r in calendar) != expected:
        reasons.append("Incomplete registered schedule")
    if sum(r['on_time_origins'] for r in calendar) < .95 * expected:
        reasons.append("Fewer than 95% of scheduled origins acknowledged on time")
    if summary['scored_days'] != 57:
        reasons.append("Missing one or more paired UTC dates")
    if summary['sample_daily_sd'] == 0:
        reasons.append("Daily gains have zero sample standard deviation")
    for coin, n in by_coin.items():
        v = n[target + '_scored']
        if n['eligible'] == 0 or v < .95 * n['eligible']:
            reasons.append(f'{coin}: no eligible observations or fewer than 95% of eligible scored')
        if v < .90 * expected:
            reasons.append(f'{coin}: fewer than 90% of all scheduled opportunities scored')
    if not validated:
        reasons.append("Frozen calibration validation failed")
    return reasons


def check_original(original, calendar, by_coin, comparisons):
    if original['phase'] != 'study' or original['mature_scheduled_origins'] != sum(r['recorded_schedule'] for r in calendar):
        raise ValueError("Calendar disagrees with frozen report")
    if original['on_time'] != sum(r['on_time_origins'] for r in calendar):
        raise ValueError("Issuance disagrees with frozen report")
    for coin, counts in by_coin.items():
        frozen = original['per_coin_coverage'][coin]
        if (counts['size_scored'], counts['timing_scored'], counts['eligible']) != (frozen['size_scored'], frozen['paths'], frozen['eligible']):
            raise ValueError(f'{coin}: coverage disagrees with frozen report')
    for target, name in [('size', 'size_existing'), ('timing', 'timing_clipped')]:
        inference = original.get(target + '_inference')
        if inference:
            s = comparisons[name]
            for key, actual in [('mean', s['mean']), ('statistic', s['mean_over_sample_daily_sd']), ('critical', s['critical'])]:
                if actual is None or not isclose(inference[key], actual, rel_tol=1e-8, abs_tol=1e-12):
                    raise ValueError(f'{target}: {key} disagrees with frozen report')
    for source, field, comp in [('size', 'gain_existing', 'size_existing'), ('barrier', 'conservative_barrier_gain', 'timing_clipped')]:
        if source in original:
            data = original[source]['overall'] if source == 'size' else original[source]
            if not isclose(data[field], comparisons[comp]['observed_days_mean'], rel_tol=1e-8, abs_tol=1e-12):
                raise ValueError(f'{source}: descriptive gain disagrees with frozen report')


def average_values(sums, target, key):
    counts = [s for s in sums if s[target + '_n']]
    if not counts:
        return dict(equal_day=None, pooled=None)
    return dict(equal_day=mean(s[key]/s[target+'_n'] for s in counts),
                pooled=sum(s[key] for s in counts)/sum(s[target+'_n'] for s in counts))


def assemble(db, plan, rule, at, original=None):
    out = base_report(plan, at, rule)
    comparisons = empty_comparisons(rule['critical'])
    out['comparisons'] = comparisons
    if at < out['endpoint_ms']:
        for comparison in comparisons.values():
            comparison['scored_days'] = None
        out.update(state='pending scheduled endpoint', original_frozen_forecast=None,
                   live_performance_withheld=True, timing_overlay=dict(corrected_status='pending'))
        return out
    if original is None:
        raise ValueError("Mature endpoint requires the immutable frozen FINAL.json")
    calendar, counts, sums = collect(db, plan, out['dates_utc'])
    details, by_coin = coverage_details(plan, calendar, counts)
    for name, (target, _) in COMPARISONS.items():
        vector = [s[name]/s[target+'_n'] if s[target+'_n'] else None for s in sums]
        comparisons[name].update(summarize(vector, rule['critical']))
    check_original(original, calendar, by_coin, comparisons)
    levels = ('coverage50','coverage80','coverage95','level50','level80','level95','width95_50')
    out.update(state='fixed endpoint', original_frozen_forecast=original, calendar=calendar,
               coverage_by_date_instrument=details, coverage_by_instrument=by_coin,
               candidate_specific_size={arm:{key:average_values(sums,'size',arm+'_'+key) for key in levels} for arm in SIZE_ARMS},
               raw_arm_scores={arm:average_values(sums,'timing' if arm in PATH_ARMS else 'size','loss_'+arm)
                               for arm in (*SIZE_ARMS,*PATH_ARMS)})
    out['timing_overlay'] = timing_interpretation(original.get('timing_decision'), comparisons['timing_raw']['observed_days_mean'])
    for target, name in [('size','size_existing'),('timing','timing_clipped')]:
        comparisons[name]['original_status'] = original.get(target+'_decision')
        comparisons[name]['reported_status'] = (out['timing_overlay']['corrected_status'] if target == 'timing'
                                                  else original.get('size_decision','inconclusive coverage or calendar'))
        comparisons[name]['coverage_or_validation_reasons'] = gate_reasons(target, comparisons[name], calendar, by_coin, rule['validated'])
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, default=LIVE/'shadow.sqlite3')
    parser.add_argument('--frozen-final', type=Path, default=LIVE/'FINAL.json')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    evidence = FROZEN / 'evidence'
    plan_path, rule_path = evidence/'commitment.json', evidence/'inference-rule.json'
    if digest(plan_path) != COMMITMENT_SHA256:
        raise ValueError("Pinned December 2 commitment hash mismatch")
    plan, rule = read(plan_path), read(rule_path)
    if digest(rule_path) != plan['hashes'][str(rule_path.relative_to(ROOT))]:
        raise ValueError("Inference rule hash mismatch")
    at = time.time_ns() // 1_000_000
    original = None
    due = plan['end'] + plan['settlement_grace_ms'] + STEP
    if at >= due:
        final = read(args.frozen_final)
        if final['commitment'] != digest(plan_path) or not due <= final['asof_ms'] <= at or final['forecast']['at_ms'] != final['asof_ms']:
            raise ValueError("Frozen endpoint clock or commitment mismatch")
        original = final['forecast']
    if not args.ledger.is_file():
        raise FileNotFoundError(args.ledger)
    with sqlite3.connect(args.ledger.resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        result = assemble(db, plan, rule, at, original)
    result['evidence'] = dict(ledger=str(args.ledger.resolve()), commitment_sha256=digest(plan_path),
                              inference_rule_sha256=digest(rule_path), implementation_sha256=digest(Path(__file__)),
                              frozen_final_sha256=digest(args.frozen_final) if original is not None else None)
    formatted = json.dumps(result, indent=2, allow_nan=False) + '\n'
    if args.output is None:
        print(formatted, end='')
        return
    path = args.output.resolve()
    if path == args.ledger.resolve() or path == args.frozen_final.resolve() or path.is_relative_to(FROZEN) or path.is_relative_to(LIVE):
        raise ValueError("Output must be outside frozen evidence and the read-only ledger")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as fp:
        fp.write(formatted)
    os.replace(fp.name, path)


if __name__ == '__main__':
    main()
