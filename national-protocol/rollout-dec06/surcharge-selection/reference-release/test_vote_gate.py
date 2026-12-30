import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from gate_checks import inspect
from protocol import P
from test_protocol import fixture
from vote_reconciliation import reconcile, write_adjustments


class ReconciliationTests(unittest.TestCase):
    def test_materiality_and_missing(self):
        b=pd.DataFrame(dict(county=["A","A","B","C"],population=[0,1,2,3],
                            d=[None,9900.,10100.,80000.],r=[0.,0.,1.,None]),index=list("abcd"))
        controls=pd.DataFrame(dict(d=[10000,10000,80000],r=[1,1,1]),index=["A","B","C"])
        adjusted,report=reconcile(b,controls,dict(d=100000,r=3),P["vote_gate"],["d","r"])
        self.assertEqual(report["zero_fills"]["d"],["a"])
        self.assertEqual(adjusted.d.tolist(),[0,10000,10000,80000])
        self.assertFalse(any("d:" in f or "d/" in f for f in report["flags"]))
        self.assertTrue(any("no existing" in f for f in report["flags"]))
        self.assertTrue(any("unresolved" in f for f in report["flags"]))
        b.at["b","d"]-=1
        b.at["c","d"]+=1
        _,report=reconcile(b,controls,dict(d=100000),P["vote_gate"],["d"])
        self.assertEqual(sum("exceeds materiality" in f for f in report["flags"]),2)

    def test_fractional_scaling(self):
        b=pd.DataFrame(dict(county=["A","A"],population=[1,2],d=[250.125,750.875]))
        official=pd.DataFrame(dict(d=[1000]),index=["A"])
        adjusted,report=reconcile(b,official,dict(d=1000),P["vote_gate"],["d"])
        self.assertEqual(report["flags"],[])
        self.assertAlmostEqual(adjusted.d[0]/adjusted.d[1],250.125/750.875)
        self.assertAlmostEqual(adjusted.d.sum(),1000)
        b.loc[0,"d"]+=0.001
        _,report=reconcile(b,official,dict(d=1000),P["vote_gate"],["d"])
        self.assertTrue(any("statewide change" in f for f in report["flags"]))

    def test_block_log_round_trip(self):
        b=pd.DataFrame(dict(county=["A","A","A"],population=[0,2,3],d=[None,300.,700.5]),index=["z","x","y"])
        result,log=reconcile(b,pd.DataFrame({"d":[1000]},index=["A"]),{"d":1000},P["vote_gate"],["d"])
        self.assertFalse(log["flags"])
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"ledger.csv.gz"
            write_adjustments(path,b,result)
            blob=path.read_bytes()
            write_adjustments(path,b,result)
            self.assertEqual(blob,path.read_bytes())
            rows=pd.read_csv(path).set_index("block")
            self.assertEqual(len(rows),3)
            self.assertEqual(rows.at["z","reason"],"unpopulated missing block")
            for block in b.index:self.assertAlmostEqual(rows.at[block,"adjusted"],result.at[block,"d"])

    def test_multiple_gate_failures(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            cfg=fixture(root)
            (root/"points.gpkg").unlink()
            (root/"rook.csv").write_text("left,right\nu0,u0\n")
            checks=inspect(cfg,root)
            for name in ("points","edges","hash/points.gpkg","hash/rook.csv"):
                self.assertEqual(checks[name]["status"],"fail")
            self.assertEqual(checks["population"]["status"],"pass")
            self.assertEqual(checks["population_points"]["status"],"unavailable")
