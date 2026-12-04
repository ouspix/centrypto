import tempfile
import unittest
from pathlib import Path
import numpy as np

from rules import BAR,LAG,SLOT,COINS,epoch,state,leader_signal,flow_signal,opportunity,proxy_net,path_outcome
from shadow import Recorder
from evaluate import holm,statistical,collect_rows,evaluate


class StudyTests(unittest.TestCase):
    def test_numeric_gates_and_lagged_leader(self):
        slow=[2.]*60+[3.]*9+[7.]*3
        self.assertTrue(state(slow)["multiscale"])
        self.assertFalse(state([4.]*72)["simple"])
        self.assertIsNone(state([1.]*71+[None]))
        self.assertIsNone(leader_signal([-15,18],1,"SOL"))
        self.assertIsNone(leader_signal([15,17],10,"SOL"))
        self.assertEqual(leader_signal([15,17],1,"SOL")[0],1)
        self.assertIsNone(flow_signal(dict(count=20,buy=3000,sell=2500)))

    def test_same_winner_and_missing_quote(self):
        s=dict(simple=True,multiscale=False)
        f={"SOL":dict(leadership=(1,3),flow=None,eligible=True,state=s),
           "XRP":dict(leadership=(1,1),flow=(1,3),eligible=True,state=dict(simple=True,multiscale=True))}
        p=opportunity(f)
        self.assertFalse(p["leadership"]["multiscale"])
        self.assertEqual(p["leadership"]["asset"],"SOL")
        self.assertIsNone(proxy_net(1,None,None,2.5))

    def test_exact_fee_notional_and_chop(self):
        a=dict(bid=99,ask=100,bid_size=10,ask_size=10)
        b=dict(bid=101,ask=102,bid_size=10,ask_size=10)
        expected=100 - 7*(1+1.01)
        self.assertAlmostEqual(proxy_net(1,a,b,2.5),expected)
        self.assertEqual(path_outcome(1,[100.,100.2]*8)["regime"],"chop")
        self.assertEqual(path_outcome(1,np.linspace(100,101,16))["regime"],"aligned_expansion")

    def test_cutoff_duplicate_and_clocked_quotes(self):
        t=epoch("warmup_utc")+2*BAR
        with tempfile.TemporaryDirectory() as tmp:
            r=Recorder(Path(tmp)/"temp.sqlite3","fixture")
            r.start_stream(t-1000)
            for received,tid in [(t+10,1),(t+20,1),(t+BAR+LAG+1,2)]:
                r.ingest(dict(channel="trades",data=[dict(coin="BTC",time=t+5,tid=tid,side="B",px=10,sz=2)]),received)
            self.assertEqual(r.bins[t,"BTC"].count,1)
            self.assertEqual(r.stats["duplicate_trade"],1)
            self.assertEqual(r.stats["late_trade"],1)
            self.assertIsNone(r.quote("BTC",t))
            for received,bid in [(t,9),(t+10,9.5)]:
                q=dict(time=t-100,coin="BTC",levels=[[dict(px=bid,sz=10)],[dict(px=10,sz=10)]])
                r.ingest(dict(channel="l2Book",data=q),received)
            self.assertEqual(r.quote("BTC",t)["bid"],9)
            r.stop_stream()
            self.assertIsNone(r.quote("BTC",t))
            r.db.close()

    def test_resampling_and_holm(self):
        d=epoch("start_utc")//86400000
        out=statistical([d,d+1,d+2],[2,4,8],[1,2,4],7)
        self.assertEqual(out["estimate"],2)
        self.assertEqual(out["low"],2)
        self.assertEqual(holm({"a":.01,"b":.04}),{"a":.02,"b":.04})
        arms,pairs,decision=evaluate([],0.)
        self.assertEqual([x["disposition"] for x in decision],["unresolved_coverage"]*2)


if __name__=="__main__":
    unittest.main(verbosity=2)
