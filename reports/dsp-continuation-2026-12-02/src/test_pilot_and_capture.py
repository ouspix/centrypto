import os,tempfile,unittest
from types import SimpleNamespace
import numpy as np
from shared import *
from pilot import outcomes
import shadow
class PilotTests(unittest.TestCase):
    def events(self,up,down,gap=None):
        p=SimpleNamespace(times=np.array([1000]),active=np.array([[True]]))
        a=np.full((64,1),100.);h=a.copy();l=a.copy()
        for i in up:h[i]=101
        for i in down:l[i]=99
        if gap is not None:h[gap]=np.nan
        tape=SimpleNamespace(open=a,high=h,low=l,available_at=(np.arange(64)[:,None]+1)*MIN,ix=lambda x:np.asarray(x)//MIN)
        return outcomes(tape,p,np.array([0]),np.ones((1,1)),2*3600000).iloc[0]
    def test_orders_both_sides(self):
        for up,down,expect in [([1],[2],(0,1)),([2],[1],(1,0)),([1],[1],(3,3)),([],[],(2,2))]:
            r=self.events(up,down);self.assertEqual((r.long_class,r.short_class),expect)
    def test_missing_before_and_after_first_hit(self):
        self.assertEqual(self.events([2],[],gap=1).long_class,-2)
        self.assertEqual(self.events([1],[],gap=2).long_class,0)
    def test_pre_entry_extrema_excluded(self):
        self.assertEqual(self.events([0],[0]).long_class,2)
class AdapterIntegrity(unittest.TestCase):
    def test_reject_modified_snapshot(self):
        plan=read(E/'commitment.json');worker=shadow.Worker(plan)
        row=worker.parent.execute("SELECT origin,input_hashes FROM batches WHERE state='issued' ORDER BY origin DESC LIMIT 1").fetchone()
        old=shadow.F
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'live'/str(row['origin']);folder.mkdir(parents=True)
            for name in json.loads(row['input_hashes']):
                if name=='dataset.json':(folder/name).write_text('{"fault_fixture":true}')
                else:os.link(old/'live'/str(row['origin'])/name,folder/name)
            try:
                shadow.F=root
                with self.assertRaisesRegex(ValueError,'hash mismatch'):worker.predict(row['origin'])
            finally:shadow.F=old;worker.parent.close()
if __name__=='__main__':unittest.main()

