import tempfile,unittest,sqlite3
from pathlib import Path
import numpy as np
from account import money,past_liquid,crosses_funding,exits
from shadow import connection,persist,expire,valid_native
from shared import STEP
class Money(unittest.TestCase):
    def test_linear_long_short_symmetry(self):
        for exit in (50.,125.,200.):
            long=money(1,100.,exit,100.,14);short=money(-1,100.,exit,100.,14)
            self.assertEqual(long[1],-short[1]);self.assertEqual(long[2],short[2])
            self.assertAlmostEqual(short[-1],100-exit-(100+exit)*.0007)
    def test_signed_log_inverse_is_wrong_for_short(self):
        self.assertEqual(money(-1,100.,50.,100.,14)[1],50.)
        self.assertAlmostEqual(np.expm1(-np.log(.5))*100,100.)
    def test_cost_and_funding(self):
        _,gross,fee,slip,net=money(-1,100,95,100,28,2)
        self.assertEqual(gross,5);self.assertAlmostEqual(net,7-fee-slip)
    def test_future_volume_and_missing(self):
        self.assertFalse(past_liquid(101,100,10,100,20))
        self.assertFalse(past_liquid(np.nan,100,10,100,20))
    def test_exits(self):
        self.assertEqual(exits(0,2,False),300000);self.assertEqual(exits(0,2,True),420000)
        self.assertTrue(crosses_funding(3540000,3600000))
class Ledger(unittest.TestCase):
    def test_restart_expiry_and_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'shadow.sqlite3';db=connection(f);db.executemany('INSERT INTO schedule VALUES(?,?)',[(0,'fixture'),(STEP,'fixture')]);db.commit()
            rows=[('coin',{'eligible':True})]
            self.assertTrue(persist(db,0,rows,{},55000,lambda:3000));db.close()
            db=connection(f);self.assertFalse(persist(db,0,rows,{},55000,lambda:5000))
            self.assertFalse(persist(db,STEP,rows,{},55000,lambda:STEP+55000))
            expire(db,STEP+55001,55000);expire(db,STEP+55001,55000)
            self.assertEqual(db.execute('SELECT count(*) FROM forecasts').fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM batches WHERE status='missed'").fetchone()[0],1)
            with self.assertRaises(sqlite3.IntegrityError):db.execute('DELETE FROM forecasts')
            db.close()
    def test_forecast_during_commit_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=connection(Path(tmp)/'ledger');calls=iter([10,11,100])
            with self.assertRaises(TimeoutError):persist(db,0,[('coin',{})],{},100,lambda:next(calls))
            self.assertEqual(db.execute('SELECT count(*) FROM forecasts').fetchone()[0],0);db.close()
    def test_wrong_venue_symbol(self):
        self.assertFalse(valid_native({'s':'ETH'},'BTC',60000))
if __name__=='__main__':unittest.main()

