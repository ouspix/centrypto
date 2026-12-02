"""Check prospective publication with a known, matured shadow trade and a missing origin."""
import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from prospective_report import MEASUREMENT, PIN, ROOT, SNAPSHOTS, digest, main, safe_output
from sources import ARMS, MIN, STEP, read


class FinalReport(unittest.TestCase):
    def test_rejects_protected_destinations(self):
        for path in (MEASUREMENT, PIN / "trial", SNAPSHOTS / "trial",
                     ROOT / ".runtime/dsp-v3/continuation-20261202/trial"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_output(path)

    def create_fixture(self, directory):
        plan = read(PIN / "commitment.json")
        origin = plan["start"] + STEP
        deadline = plan["end"] + plan["settlement_grace_ms"] + STEP
        amounts = {arm: 100. for arm in ARMS if arm != "fixed_half_reference"}
        amounts.update(cash=0., candidate=50.)
        run_in_origin = origin - 2*STEP
        receipts = []
        coin = plan["instruments"][0]
        for name in ("shadow.sqlite3", "risk-v2.sqlite3"):
            db = sqlite3.connect(directory / name)
            db.execute("CREATE TABLE schedule(origin INTEGER PRIMARY KEY, phase TEXT)")
            db.executemany("INSERT INTO schedule VALUES (?,?)",
                           [(run_in_origin, "run-in"), (origin, "study")])
            if name == "shadow.sqlite3":
                db.executescript("""
                    CREATE TABLE availability(origin INTEGER PRIMARY KEY, available INTEGER);
                    CREATE TABLE batches(origin INTEGER PRIMARY KEY, status TEXT);
                    CREATE TABLE forecasts(origin INTEGER, coin TEXT, payload TEXT);
                    CREATE TABLE labels(origin INTEGER, coin TEXT, payload TEXT, received INTEGER);
                    CREATE TABLE evidence(origin INTEGER, coin TEXT, payload TEXT, received INTEGER);
                """)
                db.execute("INSERT INTO batches VALUES (?,?)",(origin,"forecast"))
                db.execute("INSERT INTO availability VALUES (?,?)",(origin,origin+10_000))
                for instrument in plan["instruments"]:
                    fc = dict(eligible=True, side=int(instrument==coin),
                              policy_submitted=instrument==coin, policy_amounts=amounts,
                              existing=[1.,10.,20.], capacity=1000.)
                    db.execute("INSERT INTO forecasts VALUES (?,?,?)",(origin,instrument,json.dumps(fc)))
                bars = [dict(t=origin+i*MIN, s=coin.split(":")[-1], o="100", c=str(100+i))
                        for i in range(1,5)]
                label = json.dumps(dict(minutes=bars, policy={"net": 0.}))
                db.execute("INSERT INTO labels VALUES (?,?,?,?)",(origin,coin,label,origin+6*MIN))
            else:
                db.executescript("""
                    CREATE TABLE intentions(origin INTEGER PRIMARY KEY, state TEXT, payload TEXT);
                    CREATE TABLE acknowledgments(origin INTEGER PRIMARY KEY, available INTEGER);
                """)
                payload = {instrument: dict(side=int(instrument==coin), submit=instrument==coin,
                                            amounts=amounts) for instrument in plan["instruments"]}
                db.execute("INSERT INTO intentions VALUES (?,?,?)",(origin,"written",json.dumps(payload)))
                db.execute("INSERT INTO acknowledgments VALUES (?,?)",(origin,origin+15_000))
            db.commit()
            db.close()
            receipts.append(dict(source=f"observer/{name}", backup=name, start_ms=deadline,
                                 end_ms=deadline+100, sha256=digest(directory/name)))
        (directory/"receipts.json").write_text(json.dumps(receipts))

    def test_final_cut_mature_trade_atomic_and_repeatable(self):
        def publish(arguments):
            output = io.StringIO()
            with patch.object(sys, "argv", ["report", *map(str,arguments)]), contextlib.redirect_stdout(output):
                main()
            return output.getvalue().strip()

        with tempfile.TemporaryDirectory(dir=MEASUREMENT/"economics") as temporary:
            root = Path(temporary)
            source = root/"synthetic-backup"
            source.mkdir()
            self.create_fixture(source)
            output = root/"synthetic-report"
            args = ["--snapshot", source, "--output", output, "--require-final"]
            with self.assertRaisesRegex(ValueError, "grace have not elapsed"):
                publish([*args, "--as-of", "2026-12-05T00:00:00Z"])
            self.assertFalse(output.exists())
            expected = str(output/"manifest.json")
            self.assertEqual(publish(args), expected)
            data = pd.read_csv(output/"risk-comparison.csv")
            candidates = data.query("period=='study' and arm=='candidate' and normalization=='frozen'")
            self.assertEqual(set(candidates.version), {"v1", "v2"})
            for record in candidates.itertuples():
                self.assertEqual(record.scored_positions, 1)
                self.assertEqual(record.priced_paths_without_final_policy_label, 0)
                self.assertEqual(record.gross_usd, 2.)
                self.assertAlmostEqual(record.net_usd, 2.-.0007*(50.+52.))
                self.assertTrue(pd.isna(record.identified_portfolio_cash_drawdown))
            self.assertEqual(publish(args), expected)
            with self.assertRaises(FileExistsError):
                publish(args[:-1])
            (output/"unresolved.csv").write_text("wrong")
            with self.assertRaisesRegex(ValueError, "failed verification"):
                publish(args)


if __name__=="__main__":
    unittest.main()
