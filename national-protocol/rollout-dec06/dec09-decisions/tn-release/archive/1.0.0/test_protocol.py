"""Synthetic data only. Exercise gates, identical continuation, and terminal decisions."""
from pathlib import Path
import json
import pickle
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

from campaign import run_chain, audit, history, dump
from protocol import Inputs, P, decide, digest, metrics, schedule


def fixture(folder):
    ids = [f"u{i}" for i in range(16)]
    u = gpd.GeoDataFrame(dict(unit_id=ids,county=[i//8 for i in range(16)],population=[100]*16,
                              current=[1+i//8 for i in range(16)]),
                         geometry=[box(i%4*1000,i//4*1000,(i%4+1)*1000,(i//4+1)*1000) for i in range(16)],crs=5070)
    votes = {}
    for race in P["elections"]:
        for p in ("D","R"):
            key = race+"_"+p
            u[key] = [10+i if p=="D" else 15+abs(i-6) for i in range(16)]
            votes[key] = int(u[key].sum())
    u.to_file(folder/"units.gpkg",layer="units")
    pts = u[["unit_id","population","geometry"]].copy()
    pts["point_id"] = ids
    pts.geometry = pts.geometry.centroid
    pts.to_file(folder/"points.gpkg",layer="points")
    edges = [(ids[i],ids[i+1]) for i in range(16) if i%4<3]+[(ids[i],ids[i+4]) for i in range(12)]
    pd.DataFrame(edges,columns=["left","right"]).to_csv(folder/"rook.csv",index=False)
    (folder/"fixture.txt").write_text("Synthetic input controls")
    dump(folder/"controls.json",dict(state="ZZ",mid_decade_redraw=False,verified_manual_edges=[],reference_plans_current_first=["current"],
         files={p.name:digest(p) for p in folder.iterdir()},certified_votes=votes,census_population=1600,
         sources={k:{"url":"https://example.invalid/fixture","file":"fixture.txt"}
                  for k in ("census","topology","plan_history",*P["elections"])}))
    return dict(state="ZZ",district_count=2,units="units.gpkg",county_column="county",
                manual_edges=[],reference_plans=["current"])


class ProtocolTests(unittest.TestCase):
    def table(self, rhat=1.005,ess=1000):
        return pd.DataFrame({"rhat":rhat,"bulk_ess":ess,"tail_ess":ess},index=metrics())

    def test_decisions(self):
        a,b,c = schedule()[:3]
        t = self.table()
        self.assertEqual(decide([(a,t)])[0],"awaiting confirmation")
        self.assertEqual(decide([(a,t),(b,t)])[0],"frozen")
        self.assertEqual(decide([(a,t),(b,self.table(ess=999))])[0],"stalled")
        bad = self.table(rhat=1.01)
        self.assertEqual(decide([(a,bad),(b,bad),(c,bad)])[0],"stalled")
        with patch.dict(P,step_cap=b):
            self.assertEqual(decide([(a,bad),(b,bad)])[0],"did not converge")
        with self.assertRaises(ValueError): decide([(b,t)])
        with self.assertRaises(ValueError): decide([(a,t.iloc[:-1])])
        for value in (np.nan,np.inf):
            self.assertEqual(decide([(a,self.table(ess=value))])[1],0)
        self.assertEqual(decide([(a,self.table(ess=800))])[1],12)

    def test_gate_resume_and_audit(self):
        with TemporaryDirectory() as tmp, patch.dict(P,first_check=8,plan_interval=4,burn_in=2,silhouette_size=64,step_cap=12):
            path = Path(tmp)
            cfg = fixture(path)
            data = Inputs(cfg,path)
            self.assertEqual(data.deviations,{"current":0.0})
            root = path/"run"
            root.mkdir()
            for i in range(8): run_chain(root,data,{},'baseline',i,8)
            out = audit(root,data,{},'baseline',8,[])
            self.assertEqual(out["status"],"running")
            self.assertEqual(history(root)[0][0],8)
            split = path/"split"
            split.mkdir()
            run_chain(split,data,{},'baseline',0,4)
            run_chain(split,data,{},'baseline',0,8)
            for filename in ("trace.csv","state.pkl","deltas.jsonl","receipt.json"):
                rel = Path("chain-0/00000008")/filename
                self.assertEqual((root/rel).read_bytes(),(split/rel).read_bytes())
            with self.assertRaises(ValueError):run_chain(split,data,{"changed":True},'baseline',0,8)
            for tier in ("compactness","counties"):
                location = path/tier
                location.mkdir()
                run_chain(location,data,{},tier,0,4)
            control = json.loads((path/"controls.json").read_text())
            for key in ("census_population","certified_votes"):
                invalid = dict(control)
                invalid[key] = 2 if key=="census_population" else {k:v+1 for k,v in control[key].items()}
                dump(path/"controls.json",invalid)
                with self.assertRaises(ValueError): Inputs(cfg,path)
            dump(path/"controls.json",control)
            edges=pd.read_csv(path/"rook.csv").iloc[:1]
            edges.to_csv(path/"rook.csv",index=False)
            control["files"]["rook.csv"]=digest(path/"rook.csv")
            dump(path/"controls.json",control)
            with self.assertRaisesRegex(ValueError,"Disconnected"): Inputs(cfg,path)





class InventoryTest(unittest.TestCase):
    def test_scope_seal_and_gate_runtime(self):
        from campaign import identity,read
        from protocol import HERE
        states = [read(p) for p in (HERE/"states").glob("*.json")]
        self.assertEqual(len(states),44)
        self.assertEqual({s["state"] for s in states if s["district_count"]==2},
                         set("HI ID ME MT NH RI WV".split()))
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            cfg=fixture(root)
            config=root/"ZZ.json"
            dump(config,cfg)
            result=identity(config,Inputs(cfg,root))
            self.assertEqual(result["release_sha256"],digest(HERE/"release.json"))

    def test_slurm_successor_once_and_terminal_stop(self):
        import continue_slurm
        from protocol import HERE
        from unittest.mock import patch
        marks=schedule()
        frame=pd.DataFrame({"rhat":1.005,"bulk_ess":950.,"tail_ess":950.},index=metrics())
        with TemporaryDirectory() as temp:
            root=Path(temp)/P["version"]/"ZZ"/"baseline"
            root.mkdir(parents=True)
            args=["continue_slurm.py","ZZ","baseline","unused",temp,"--end",str(marks[0])]
            with patch.dict("os.environ",SLURM_JOB_ID="fixture"), patch("sys.argv",args), \
                 patch.object(continue_slurm,"history",return_value=[(marks[0],frame)]), \
                 patch("subprocess.check_output",side_effect=["101;fixture","102;fixture"]) as submit:
                continue_slurm.main()
                continue_slurm.main()
                self.assertEqual(submit.call_count,2)
                self.assertIn("--dependency=afterok:101",submit.call_args_list[1].args[0])
            args[-1]=str(marks[1])
            with patch.dict("os.environ",SLURM_JOB_ID="fixture"), patch("sys.argv",args), \
                 patch.object(continue_slurm,"history",return_value=[(marks[0],frame),(marks[1],frame)]), \
                 patch("subprocess.check_output") as submit:
                continue_slurm.main()
                submit.assert_not_called()

    def test_terminal_artifacts(self):
        from campaign import read
        from protocol import HERE
        # Deterministic diagnostics exercise publication and Git provenance separately
        # from the genuine ReCom/ArviZ integration test above.
        with TemporaryDirectory() as tmp, patch.dict(P,first_check=8,plan_interval=4,burn_in=2,silhouette_size=64,step_cap=12):
            path=Path(tmp)
            data=Inputs(fixture(path),path)
            root=path/"campaign"
            root.mkdir()
            ident={"code":{}}
            for i in range(8):run_chain(root,data,ident,"baseline",i,12)
            def git_output(argv,**kw):
                if "rev-parse" in argv:return "a"*40
                filename=argv[-1].split("./")[-1]
                return b"{}" if filename=="states/ZZ.json" else (HERE/filename).read_bytes()
            with patch("campaign.diagnose",return_value=[1.001,900.,900.]):
                audit(root,data,ident,"baseline",8,[])
                self.assertEqual(history(root)[0][0],8)
                with patch("campaign.subprocess.check_output",side_effect=git_output), patch("campaign.HERE",path):
                    (path/"states").mkdir()
                    (path/"states/ZZ.json").write_bytes(b"{}")
                    for name in ("protocol.json","release.json","requirements.txt"):
                        (path/name).write_bytes((HERE/name).read_bytes())
                    audit(root,data,ident,"baseline",12,history(root))
            manifest=read(root/"audits/00000012/manifest.json")
            self.assertEqual(manifest["status"],"frozen")
            self.assertEqual(len(manifest["chain_heads"]),8)
            self.assertEqual(len(manifest["diagnostics"]),12)


if __name__=="__main__":unittest.main()
