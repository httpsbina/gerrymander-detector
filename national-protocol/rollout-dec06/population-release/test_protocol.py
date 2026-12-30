"""Synthetic data only. Exercise gates, checkpoint continuation, and terminal decisions."""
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

from campaign import run_chain, audit, history, dump, classification
from protocol import Inputs, P, decide, digest, metrics, schedule


class ReferenceContactTests(unittest.TestCase):
    def test_corner_only_and_water_gap(self):
        from protocol import reference_warnings
        import networkx as nx
        graph=nx.empty_graph(["a","b"])
        units=gpd.GeoDataFrame({"plan":[1,1]},geometry=[box(0,0,1,1),box(1,1,2,2)],index=["a","b"])
        warnings=reference_warnings(graph,units,"plan")
        self.assertEqual(warnings[0]["point_contacts"],["POINT (1 1)"])
        self.assertEqual(graph.number_of_edges(),0)
        units.at["b","geometry"]=box(2,2,3,3)
        with self.assertRaises(ValueError):
            reference_warnings(graph,units,"plan")

    def test_approved_split_needs_exact_membership_and_reference(self):
        import hashlib
        import networkx as nx
        from protocol import reference_warnings
        graph=nx.empty_graph(["a","b"])
        units=gpd.GeoDataFrame({"cd120":["02","02"],"prior":["02","02"]},
                               geometry=[box(0,0,1,1),box(2,0,3,1)],index=["a","b"])
        pins=sorted(hashlib.sha256(json.dumps([x]).encode()).hexdigest() for x in units.index)
        rule=dict(plan="cd120",district="02",component_hashes=pins)
        self.assertEqual(reference_warnings(graph,units,"cd120",[rule])[0]["reason"],"approved enacted split")
        self.assertEqual(graph.number_of_edges(),0)
        for ref,exception in [("prior",rule),("cd120",dict(rule,component_hashes=["unknown"]))]:
            with self.assertRaises(ValueError):reference_warnings(graph,units,ref,[exception])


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
    counties=u.groupby("county")[[f"{r}_{p}" for r in P["elections"] for p in ("D","R")]].sum()
    for col in list(counties): counties[col+"_county_only"]=0
    blocks = u.drop(columns="geometry").copy()
    blocks["block"] = ids
    blocks.to_csv(folder/"blocks.csv",index=False)
    blocks[["block","population"]].to_csv(folder/"roster.csv",index=False)
    counties.to_csv(folder/"county_returns.csv")
    pd.DataFrame([{"state":"ZZ","P1_001N":1600}]).to_csv(folder/"pl94.csv",index=False)
    (folder/"fixture.txt").write_text("Synthetic input controls")
    dump(folder/"controls.json",dict(state="ZZ",mid_decade_redraw=False,verified_manual_edges=[],reference_plans_current_first=["current"],
         files={p.name:digest(p) for p in folder.iterdir()},certified_votes=votes,pl94_resident_total=1600,congressional_population_total=1600,population_basis="PL94_171_2020",
         sources={k:{"url":"https://example.invalid/fixture","file":{"resident_blocks":"roster.csv","block_votes":"blocks.csv","county_returns":"county_returns.csv","census":"pl94.csv"}.get(k,"fixture.txt"),"dataset":"2020_PL94_171_P1_total"}
                  for k in ("census","topology","county_returns","resident_blocks","block_votes","plan_history",*P["elections"])}))
    return dict(state="ZZ",district_count=2,units="units.gpkg",county_column="county",
                manual_edges=[],reference_plans=["current"],population_source="PL94_171_2020")


class ProtocolTests(unittest.TestCase):
    def table(self, rhat=1.005,ess=1000):
        return pd.DataFrame({"rhat":rhat,"bulk_ess":ess,"tail_ess":ess,"classification":"varying"},index=metrics())

    def test_overlapping_and_touching_units(self):
        import shapely
        from perimeters import DistrictShapes
        geometry = np.array([box(0,0,3,2), box(1,0,4,2), box(2,1,4,3),
                             box(4,0,5,2), box(5,0,6,2), box(9,0,10,2)])
        shapes = DistrictShapes(geometry)
        for mask in range(1, 2**len(geometry)):
            labels = np.array([(mask >> i)&1 for i in range(len(geometry))])
            union = shapely.union_all(geometry[labels==1])
            self.assertAlmostEqual(shapes.compactness(labels, 1), 4*np.pi*union.area/union.length**2)

        collection = shapely.GeometryCollection([box(0,0,1,1), shapely.LineString([(1,1),(2,2)])])
        mixed = np.array([collection, box(2,2,3,3)])
        combined = shapely.union_all(mixed)
        self.assertAlmostEqual(DistrictShapes(mixed).compactness(np.array([0,0]), 0),
                               4*np.pi*combined.area/combined.length**2)

    def test_incremental_scoring_against_full(self):
        with TemporaryDirectory() as tmp, patch.dict(P, silhouette_size=128):
            root = Path(tmp)
            data = Inputs(fixture(root), root)
            # Four districts exercise unchanged districts and statewide silhouette reductions.
            data.k = 4
            labels = np.repeat(np.arange(4), 4)
            for indices in [[], [1, 4], [], [8, 12], [4, 1]]:
                if indices:
                    labels[indices] = labels[indices[::-1]]
                expected = data.score_full(labels)
                result = data.score(labels)
                self.assertEqual(result.keys(), expected.keys())
                for key in expected:
                    np.testing.assert_allclose(result[key], expected[key], rtol=1e-12, atol=1e-12)

    def test_decisions(self):
        a,b,c = schedule()[:3]
        t = self.table()
        self.assertEqual(decide([(a,t)])[0],"awaiting confirmation")
        self.assertEqual(decide([(a,t),(b,t)])[0],"frozen")
        self.assertEqual(decide([(a,t),(b,self.table(ess=999))])[0],"frozen")
        bad = self.table(rhat=1.01)
        self.assertEqual(decide([(a,bad),(b,bad),(c,bad)])[0],"running")
        with patch.dict(P,step_cap=b):
            self.assertEqual(decide([(a,bad),(b,bad)])[0],"did not converge")
        with self.assertRaises(ValueError): decide([(b,t)])
        with self.assertRaises(ValueError): decide([(a,t.iloc[:-1])])
        for value in (np.nan,np.inf):
            self.assertEqual(decide([(a,self.table(ess=value))])[1],0)
        self.assertEqual(decide([(a,self.table(ess=800))])[1],12)

    def test_constant_and_stuck(self):
        from protocol import passing
        common=np.ones((8,100))
        table=self.table()
        for samples,kind,passed in [(common,"degenerate",True),
                                    (common*np.arange(8)[:,None],"stuck",False),
                                    (common*np.nan,"invalid",False)]:
            self.assertEqual(classification(samples),kind)
            table.loc[metrics()[0]]=[np.nan,np.nan,np.nan,kind]
            self.assertEqual(bool(passing(table).iloc[0]),passed)
        mixed=common.copy()
        mixed[-1,-1]=2
        self.assertEqual(classification(mixed),"varying")

    def test_projected_stall(self):
        checks=[]
        for step in schedule():
            checks.append((step,self.table(rhat=1.02,ess=19.18)))
            if step>=50000:break
        self.assertEqual(decide(checks)[0],"running")
        step=schedule()[len(checks)]
        just_floor=800*step/P["step_cap"]
        self.assertEqual(decide(checks+[(step,self.table(rhat=1.02,ess=just_floor))])[0],"running")
        self.assertEqual(decide(checks+[(step,self.table(ess=19.18))])[0],"stalled")
        # A different ESS column failing at the second look cannot trigger a stall.
        checks[-1][1]["tail_ess"]=1000
        other=self.table(ess=19.18)
        other["bulk_ess"]=1000
        self.assertEqual(decide(checks+[(step,other)])[0],"running")

    def test_county_ballots_and_adjustment(self):
        from protocol import reconcile_votes, reconcile_population
        with TemporaryDirectory() as tmp:
            root=Path(tmp);cfg=fixture(root)
            u=gpd.read_file(root/"units.gpkg",layer="units").set_index("unit_id").sort_index()
            ctrl=json.loads((root/"controls.json").read_text())
            field="pres2024_D"
            returns=pd.read_csv(root/"county_returns.csv",dtype={"county":str}).set_index("county")
            returns.loc["0",field+"_county_only"]=5
            returns.loc["0",field]+=5
            returns.to_csv(root/"county_returns.csv")
            ctrl["certified_votes"][field]+=5
            with self.assertRaisesRegex(ValueError,"statewide change"):
                reconcile_votes(cfg,ctrl,u,root)
            with patch.dict(P["vote_gate"],state_fraction=0.05):
                votes,ledger=reconcile_votes(cfg,ctrl,u,root)
            factor=next(row for row in ledger["factors"] if row["county"]=="0" and row["field"]==field)
            self.assertAlmostEqual(factor["adjustment"],5)
            self.assertAlmostEqual(votes["pres2024"][:,0].sum(),ctrl["certified_votes"][field])
            ctrl["population_basis"]=cfg["population_source"]="official_prison_adjusted"
            u["pl94_population"]=u.population.copy()
            u.iloc[0,u.columns.get_loc("population")]-=2
            ctrl["congressional_population_total"]-=2
            u.population.rename("adjusted_population").to_csv(root/"adjusted.csv")
            ctrl["files"]["adjusted.csv"]=digest(root/"adjusted.csv")
            ctrl["sources"]["adjusted_population"]={"file":"adjusted.csv","url":"https://example.invalid/fixture"}
            self.assertEqual(reconcile_population(cfg,ctrl,u,root)["net_adjustment"],-2)
            ctrl["sources"]["census"]["dataset"]="apportionment"
            with self.assertRaisesRegex(ValueError,"PL 94-171"):
                reconcile_population(cfg,ctrl,u,root)

    def test_checkpoint_contiguity_and_population(self):
        with TemporaryDirectory() as tmp, patch.dict(P, silhouette_size=128):
            root=Path(tmp)
            data=Inputs(fixture(root),root)
            data.audit_assignment(data.refs["current"])
            fragmented=np.arange(16)%2
            with self.assertRaisesRegex(ValueError,"Disconnected"):
                data.audit_assignment(fragmented)
            unequal=data.refs["current"].copy()
            unequal[0]=1
            with self.assertRaisesRegex(ValueError,"population"):
                data.audit_assignment(unequal)
            campaign=root/"invalid-run";campaign.mkdir()
            with patch.object(data,"audit_assignment",side_effect=[None,ValueError("bad head")]):
                with self.assertRaisesRegex(ValueError,"bad head"):
                    run_chain(campaign,data,{},"baseline",0,P["plan_interval"])
            self.assertFalse(any(p.name.isdigit() for p in (campaign/"chain-0").iterdir()))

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
            prefix = split/"chain-0/00000004"
            pins = {f.name: digest(f) for f in prefix.iterdir()}
            run_chain(split,data,{},'baseline',0,8)
            self.assertEqual(pins, {f.name: digest(f) for f in prefix.iterdir()})
            resumed = pd.read_csv(split/"chain-0/00000008/trace.csv")
            self.assertEqual(resumed.step.tolist(), [5, 6, 7, 8])
            with self.assertRaises(ValueError):run_chain(split,data,{"changed":True},'baseline',0,8)
            for tier in ("compactness","counties"):
                location = path/tier
                location.mkdir()
                run_chain(location,data,{},tier,0,4)
            control = json.loads((path/"controls.json").read_text())
            for key in ("pl94_resident_total","certified_votes"):
                invalid = dict(control)
                invalid[key] = 2 if key=="pl94_resident_total" else {k:v+1 for k,v in control[key].items()}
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
        frame=pd.DataFrame({"rhat":1.005,"bulk_ess":950.,"tail_ess":950.,"classification":"varying"},index=metrics())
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
