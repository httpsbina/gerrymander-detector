"""Local cost benchmark with real Texas inputs; no national chain is enrolled."""
import argparse
import json
import os
import platform
import pickle
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

import geopandas as gpd
import numpy as np
import pandas as pd
from gerrychain import Graph
from pyproj import Transformer
from scipy.spatial.distance import cdist

from campaign import run_chain
from protocol import HERE, Inputs, P, digest, Path


def inputs():
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise ValueError("Run with PYTHONHASHSEED=0")
    proj = HERE.parent
    candidate = proj/"redraw-comparison-20261124/refined_candidate/refined_tx_parts.gpkg"
    cache = proj/"httpsbina/gerrymander-paper-cleanup/outputs/analysis/geographic_measurement_20261109/tx_points.npz"
    master = proj/"httpsbina/gerrymander-detector/outputs/analysis/rdh_rebuild_2026-11-02/tx_block_audit/blocks_master.csv"
    mapping = proj/"redraw-comparison-20261124/block_parts/block_part_assignments.csv"
    u = gpd.read_file(candidate,layer="precincts")
    if digest(candidate)!=json.loads((candidate.parent/"provenance.json").read_text())["candidate_sha256"]:
        raise ValueError("Candidate differs from audited TX graph")
    g = Graph.from_geodataframe(u,adjacency="rook")
    if len(g)!=10228 or g.number_of_edges()!=28150: raise ValueError("TX topology differs")
    data = Inputs.__new__(Inputs)
    data.graph, data.k, data.ids, data.cfg = g,38,list(u.UNIQUE_ID),{"state":"TX"}
    data.pop = u.TOTPOP.to_numpy()
    for i,v in enumerate(data.pop): g.nodes[i]["population"]=int(v)
    data.ideal = data.pop.sum()/38
    w,s,e,n=u.to_crs(4326).total_bounds
    crs=f"+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m"
    data.geometry=u.to_crs(crs).geometry.to_numpy()
    data.refs={"current":u.CONG_DIST.to_numpy(int)-1}
    data.counties=u.COUNTY_FIPS.to_numpy()
    P["elections"]=["pres2024","sen2024_timing_only"]
    data.votes=dict(zip(P["elections"],[u[cols].to_numpy() for cols in
                  (["G24PREDHAR","G24PRERTRU"],["G24USSDALL","G24USSRCRU"])]))
    pts=np.load(cache)
    b=pd.read_csv(master,usecols=["GEOID20","TOTPOP"],dtype={"GEOID20":str}).merge(
        pd.read_csv(mapping,dtype={"GEOID20":str}),on="GEOID20",validate="one_to_one").set_index("GEOID20").loc[pts["geoids"]]
    data.mass=b.TOTPOP.to_numpy()
    data.point_units=b.polygon_part.to_numpy()
    np.testing.assert_array_equal(np.bincount(data.point_units,weights=data.mass),data.pop)
    data.xy=np.column_stack(Transformer.from_crs(5070,crs,always_xy=True).transform(*pts["coordinates"].T))
    data.radius=np.sqrt(np.average(((data.xy-np.average(data.xy,axis=0,weights=data.mass))**2).sum(axis=1),weights=data.mass))
    sample=np.random.default_rng(P["silhouette_seed"]).choice(len(b),P["silhouette_size"],p=data.mass/data.mass.sum())
    data.sample_units=data.point_units[sample]
    data.distances=cdist(data.xy[sample],data.xy[sample])
    return data, [candidate,cache,master,mapping]


class Profile:
    def __init__(self, warmup):
        self.warmup = warmup
        self.totals = {}
        self.reset()

    def reset(self):
        self.last_wall, self.last_cpu = perf_counter(), process_time()

    def __call__(self, phase, step):
        wall, cpu = perf_counter(), process_time()
        key = phase if step > self.warmup or phase=="startup" else "warmup"
        elapsed = self.totals.setdefault(key, [0., 0.])
        elapsed[0] += wall - self.last_wall
        elapsed[1] += cpu - self.last_cpu
        self.last_wall, self.last_cpu = wall, cpu


def measure(steps, reference):
    if steps < 100 or steps % 100: raise ValueError("Use whole 100-step segments")
    release = digest(HERE/"release.json")
    sources = {name: digest(HERE/name) for name in ("protocol.py","perimeters.py","campaign.py","time_texas.py")}
    loaded = perf_counter()
    data, files = inputs()
    input_seconds = perf_counter() - loaded
    if reference:
        data.score = getattr(data, "score_full", data.score)
    warmup = 100
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        profile = Profile(warmup)
        run_chain(root,data,{"timing_only":True},"baseline",0,steps+warmup,profile)
        # Sample saved assignments outside both timers for an independent full-score comparison.
        # Perform the comparisons after measuring restart to avoid warming its file pages here.
        # Validate and load the committed head without charging subsequent proposals to restart.
        restart = Profile(0)
        run_chain(root,data,{"timing_only":True},"baseline",0,steps+warmup,restart)
        parity = []
        if not reference:
            boundaries = [100, (steps//200)*100 + 100, steps+100]
            for boundary in sorted(set(boundaries)):
                with (root/"chain-0"/f"{boundary:08d}"/"state.pkl").open("rb") as f:
                    labels, _ = pickle.load(f)
                fast, full = data.score(labels), data.score_full(labels)
                for key in full:
                    np.testing.assert_allclose(fast[key], full[key], rtol=1e-10, atol=1e-12)
                parity.append({"step":boundary,"absolute_errors":{key:abs(float(fast[key]-full[key])) for key in full}})
            # A new process reconstructs the derived geometry and score caches on its first draw.
            # Reuse immutable loaded inputs, but discard every scoring cache before measuring.
            for attr in ("_score_labels", "_scores", "_shapes", "_geo", "_averages", "_district_votes"):
                delattr(data, attr)
            begin_wall, begin_cpu = perf_counter(), process_time()
            data.score(labels)
            cold_score = [perf_counter()-begin_wall, process_time()-begin_cpu]
        else:
            cold_score = None
    return {"protocol":P["version"],"host":platform.platform(),"units":len(data.ids),"points":len(data.mass),
            "chain_count":1,"tier":"baseline","steps_timed":steps,"warmup":warmup,"reference_scorer":reference,
            "full_score_comparisons":parity,"cold_scoring_cache_and_first_score":cold_score,
            "timing_columns":["wall_seconds","process_cpu_seconds"],"phases":profile.totals,
            "input_load_wall_seconds":input_seconds,"warm_resume_lineage_and_state":restart.totals["startup"],
            "release_at_start_sha256":release,"timed_source_files":sources,
            "purpose":"engineering timing with actual 2024 Senate votes in the second contest slot",
            "file_sha256":{f.name:digest(f) for f in files}}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--steps",type=int,default=3000)
    parser.add_argument("--reference",action="store_true")
    args=parser.parse_args()
    result=measure(args.steps,args.reference)
    with args.output.open("x") as f: json.dump(result,f,indent=2)
