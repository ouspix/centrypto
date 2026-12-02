"""Synthetic endpoint tests using the actual pinned evaluator on disposable ledgers."""
import json
from math import sqrt
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import report

sys.path.insert(0, str(report.FROZEN/'src'))
from evaluate import score as frozen_score

PLAN = report.read(report.FROZEN/'evidence/commitment.json')
RULE = report.read(report.FROZEN/'evidence/inference-rule.json')
PLAN = dict(PLAN, instruments=['fixture:perp:A'], features=['fixture'])
DUE = PLAN['end'] + PLAN['settlement_grace_ms'] + report.STEP
COIN = PLAN['instruments'][0]


def example(first, positive, day):
    if first:
        incumbent, candidate = .8, 1-sqrt(.02)
    else:
        incumbent, candidate = (sqrt(.02), .1) if positive else (.1, sqrt(.02))
    forecast = dict(eligible=True, high_vol=False, policy_reason='fixture', policy_submitted=False,
                    input_age_minutes=[1.0], existing=[1.,3.,5.], recent=[3.,5.,8.], recalibration=[3.,4.,5.],
                    candidate=[2.5, 3.5, 4.5 + day / 100.], barrier=[candidate]*5,
                    barrier_existing=[incumbent]*5, barrier_vol=[.4]*5)
    label = dict(actual=2., path_valid=True, hit=1 if first else 6)
    return json.dumps(forecast), json.dumps(label)


def fixture(positive=False):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript('''CREATE TABLE schedule(origin INTEGER PRIMARY KEY,phase TEXT);
        CREATE TABLE availability(origin INTEGER PRIMARY KEY,available INTEGER);
        CREATE TABLE batches(origin INTEGER PRIMARY KEY,status TEXT,completed INTEGER);
        CREATE TABLE forecasts(origin INTEGER,coin TEXT,payload TEXT,PRIMARY KEY(origin,coin));
        CREATE TABLE labels(origin INTEGER,coin TEXT,received INTEGER,payload TEXT,PRIMARY KEY(origin,coin));
        CREATE TABLE evidence(origin INTEGER,coin TEXT,kind TEXT,received INTEGER,payload TEXT,PRIMARY KEY(origin,coin,kind));''')
    for day in range(57):
        positive_count = 144 if day == 0 else (145 if day <= 28 else 143)
        values = [example(first, positive, day) for first in (False, True)]
        for idx in range(288):
            origin = PLAN['start'] + day * report.DAY + idx * report.STEP
            f, y = values[idx < positive_count]
            db.execute("INSERT INTO schedule VALUES(?,'study')",(origin,))
            db.execute("INSERT INTO availability VALUES(?,?)",(origin,origin+1200))
            db.execute("INSERT INTO batches VALUES(?,'computed',?)",(origin,origin+1100))
            db.execute("INSERT INTO forecasts VALUES(?,?,?)",(origin,COIN,f))
            db.execute("INSERT INTO labels VALUES(?,?,?,?)",(origin,COIN,origin+report.STEP+100,y))
    db.commit()
    return db


def actual_frozen_and_overlay(db):
    orig = frozen_score(db, PLAN, 'study', DUE)
    return orig, report.assemble(db, PLAN, RULE, DUE, orig)


class EndpointTests(unittest.TestCase):
    def test_equal_counts_raw_positive_conservative_negative(self):
        with fixture() as db:
            orig, out = actual_frozen_and_overlay(db)
        self.assertEqual(orig, out['original_frozen_forecast'])
        self.assertEqual(json.loads(json.dumps(out, allow_nan=False))['original_frozen_forecast'], orig)
        self.assertEqual(orig['timing_decision'], 'loss of predictive accuracy')
        cleaned = out['timing_overlay']
        self.assertEqual(cleaned['corrected_status'], 'failed conservative delivery-timing criterion')
        self.assertEqual(cleaned['raw_descriptive_direction'], 'lower candidate Brier loss')
        for metric, effect in [('timing_clipped',-.005), ('timing_raw',.005)]:
            s = out['comparisons'][metric]
            self.assertEqual(s['scored_days'], 57)
            self.assertAlmostEqual(s['mean'], effect, places=12)
            self.assertAlmostEqual(s['critical_times_daily_sd'],RULE['critical']*s['sample_daily_sd'])
        self.assertEqual(len(out['coverage_by_date_instrument']),57)
        coin = out['coverage_by_instrument'][COIN]
        self.assertEqual(coin['timing_scored'], 57*288)
        first = sum(row['first_minute_hits'] for row in out['coverage_by_date_instrument'])
        self.assertEqual(first, 57*144)
        self.assertEqual(out['candidate_specific_size']['candidate']['coverage50']['pooled'],1)
        self.assertEqual(out['candidate_specific_size']['existing']['coverage50']['pooled'],0)
        self.assertAlmostEqual(out['candidate_specific_size']['candidate']['width95_50']['equal_day'], 2.28)
        self.assertEqual(out['candidate_specific_size']['existing']['width95_50']['equal_day'],4)
        self.assertEqual(len(out['comparisons']),6)
        self.assertNotEqual(out['comparisons']['size_recent']['mean'],out['comparisons']['size_existing']['mean'])
        self.assertNotEqual(out['comparisons']['timing_raw']['mean'],out['comparisons']['timing_recent']['mean'])

    def test_positive_gate_then_missing_date_and_partial_size(self):
        with fixture(positive=True) as db:
            orig, out = actual_frozen_and_overlay(db)
            self.assertEqual(orig['timing_decision'], 'predictive replication within simulated class')
            self.assertEqual(out['timing_overlay']['corrected_status'], orig['timing_decision'])
            # Remove one day of full paths; leave the first-day size endpoints in the genuine partial schema.
            db.execute("""INSERT INTO evidence SELECT origin,coin,'partial_endpoint',received,
                json_set(payload,'$.path_valid',json('false')) FROM labels WHERE origin < ?""",(PLAN['start']+report.DAY,))
            db.execute("DELETE FROM labels WHERE origin < ?",(PLAN['start']+report.DAY,))
            orig,out = actual_frozen_and_overlay(db)
            self.assertEqual(orig['timing_decision'],'inconclusive coverage or calendar')
            self.assertEqual(out['timing_overlay']['corrected_status'], orig['timing_decision'])
            self.assertIsNone(out['comparisons']['timing_clipped']['daily_gains'][0])
            self.assertIsNone(out['comparisons']['timing_clipped']['mean_over_sample_daily_sd'])
            self.assertEqual(out['comparisons']['size_existing']['scored_days'],57)
            self.assertEqual(out['coverage_by_date_instrument'][0]['partial_endpoint_only'],288)
            self.assertIn('Missing one or more paired UTC dates',out['comparisons']['timing_clipped']['coverage_or_validation_reasons'])

    def test_hard_clock_and_unavailable_final(self):
        # No ledger is even queried in the pre-endpoint branch.
        for at in [PLAN['start']-1, PLAN['end'], DUE-1]:
            result=report.assemble(None, PLAN, RULE, at)
            self.assertEqual(result['timing_overlay']['corrected_status'],'pending')
            self.assertTrue(all(x is None for x in result['comparisons']['timing_raw']['daily_gains']))
        with self.assertRaisesRegex(ValueError,'FINAL.json'):
            report.assemble(None, PLAN, RULE, DUE)

    def test_missing_issuance_and_coin_coverage(self):
        with fixture() as db:
            # Leave every day represented but make acknowledgements exactly at the deadline late.
            db.execute('UPDATE availability SET available=origin+? WHERE origin%? < ?',
                       (PLAN['deadline_ms'],report.DAY,report.DAY//8))
            orig,out = actual_frozen_and_overlay(db)
        self.assertEqual(out['timing_overlay']['corrected_status'],orig['timing_decision'])
        self.assertEqual(orig['timing_decision'],'inconclusive coverage or calendar')
        reasons=out['comparisons']['timing_clipped']['coverage_or_validation_reasons']
        self.assertIn('Fewer than 95% of scheduled origins acknowledged on time',reasons)
        self.assertIn(COIN+': fewer than 90% of all scheduled opportunities scored',reasons)

    def test_other_original_states_and_constant_series(self):
        for status in ('pending','inconclusive precision','inconclusive validation','inconclusive coverage or calendar'):
            self.assertEqual(report.timing_interpretation(status,-.02)['corrected_status'],status)
        self.assertIsNone(report.summarize([.001]*57, RULE['critical'])['mean_over_sample_daily_sd'])

    def test_cli_mature_snapshot_with_missing_contracts_keeps_files_immutable(self):
        real_plan = report.read(report.FROZEN/'evidence/commitment.json')
        with TemporaryDirectory() as temp, fixture() as db:
            path = Path(temp)
            ledger, final, output = (path/item for item in ('copy.sqlite3','FINAL.json','overlay.json'))
            for table in ('forecasts','labels'):
                db.execute(f'UPDATE {table} SET coin=?',(real_plan['instruments'][0],))
            db.commit()
            with sqlite3.connect(ledger) as dest:
                db.backup(dest)
            original = frozen_score(db, real_plan, 'study', DUE)
            final.write_text(json.dumps(dict(asof_ms=DUE, commitment=report.COMMITMENT_SHA256, forecast=original)))
            before = (report.digest(ledger), report.digest(final))
            argv = ['report.py','--ledger',str(ledger),'--frozen-final',str(final),'--output',str(output)]
            with patch.object(sys,'argv',argv), patch.object(report.time,'time_ns',return_value=DUE*1_000_000):
                report.main()
            out = report.read(output)
            self.assertEqual(before,(report.digest(ledger),report.digest(final)))
            self.assertEqual(out['original_frozen_forecast'],original)
            self.assertEqual(len(out['coverage_by_date_instrument']),57*14)
            absent = next(r for r in out['coverage_by_date_instrument'] if r['instrument']==real_plan['instruments'][1])
            self.assertEqual(absent['missing_forecast_on_time'],288)
            self.assertEqual(absent['ineligible'],0)
            self.assertEqual(out['timing_overlay']['corrected_status'],'inconclusive coverage or calendar')


def export_examples(root):
    root.mkdir(exist_ok=False, parents=True)
    summary = dict(source='Synthetic full calendar with one artificial instrument, independent of live performance.',
                   critical=RULE['critical'])
    for mode, positive in [('regression', False), ('positive_gate', True)]:
        with fixture(positive) as db:
            original, out = actual_frozen_and_overlay(db)
        out['fixture'] = True
        (root/(mode+'.json')).write_text(json.dumps(out, indent=2, allow_nan=False)+'\n')
        scores = out['comparisons']
        summary[mode] = dict(scheduled=out['coverage_by_instrument'][COIN]['scheduled'],
                             first_minute_hits=sum(row['first_minute_hits'] for row in out['coverage_by_date_instrument']),
                             raw_mean=scores['timing_raw']['mean'], clipped_mean=scores['timing_clipped']['mean'],
                             clipped_daily_sd=scores['timing_clipped']['sample_daily_sd'],
                             frozen_statistic=original['timing_inference']['statistic'],
                             original_status=original['timing_decision'], overlay=out['timing_overlay'],
                             candidate_width_95_50=out['candidate_specific_size']['candidate']['width95_50'],
                             incumbent_width_95_50=out['candidate_specific_size']['existing']['width95_50'])
    (root/'fixture-evidence.json').write_text(json.dumps(summary, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--examples':
        export_examples(Path(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
