"""Shared data contract, frozen schedule, measurements and eligibility decision."""
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely
from gerrychain import Graph
from scipy.spatial.distance import cdist


HERE = Path(__file__).resolve().parent
P = json.loads((HERE / "protocol.json").read_text())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def metrics():
    return [f"{race}.{stat}" for race in P["elections"] for stat in P["election_statistics"]] + P["geographic_statistics"]


def schedule():
    checkpoints = [P["first_check"]]
    interval = P["plan_interval"]
    while checkpoints[-1] < P["step_cap"]:
        nxt = math.ceil(checkpoints[-1] * P["growth_ratio"] / interval) * interval
        checkpoints.append(min(nxt, P["step_cap"]))
    return checkpoints


def decide(history):
    """Input is a contiguous prefix of (step, indexed diagnostics frame) pairs."""
    if not history or [step for step, _ in history] != schedule()[:len(history)]:
        raise ValueError("Missing or off-schedule checkpoint")
    floors = P["thresholds"]
    counts, declines = [], []
    previous = None
    for step, frame in history:
        if sorted(frame.index) != sorted(metrics()):
            raise ValueError("Incomplete or duplicate statistics")
        values = frame.loc[metrics(), ["rhat","bulk_ess","tail_ess"]].astype(float)
        passed = (np.isfinite(values).all(axis=1) & values.rhat.gt(0) & values.rhat.lt(floors["rhat_lt"])
                  & values.bulk_ess.ge(floors["bulk_ess_min"]) & values.tail_ess.ge(floors["tail_ess_min"]))
        counts.append(int(passed.sum()))
        if previous is not None:
            falls = values[["bulk_ess","tail_ess"]].lt(previous[["bulk_ess","tail_ess"]])
            declines = [(key, col) for key in falls.index for col in falls if falls.at[key,col]]
        previous = values
    n = len(metrics())
    confirmed = counts[-P["confirmation_checks"]:] == [n] * P["confirmation_checks"]
    recent = counts[-P["stall_checkpoints"]:]
    flat = len(recent) == P["stall_checkpoints"] and all(b <= a for a,b in zip(recent,recent[1:]))
    stalled = bool(declines and P["stall_on_any_ess_drop"]) or flat
    if confirmed and not stalled:
        status = "frozen"
    elif step == P["step_cap"]:
        status = "did not converge"
    elif stalled:
        status = "stalled"
    else:
        status = "awaiting confirmation" if counts[-1] == n else "running"
    return status, counts[-1], declines


def whole(series):
    return series.notna().all() and (series >= 0).all() and (series % 1 == 0).all()


def silhouette(distances, labels):
    groups, inv, counts = np.unique(labels,return_inverse=True,return_counts=True)
    avg = np.column_stack([distances[:,labels==g].mean(axis=1) for g in groups])
    at = np.arange(len(labels))
    within = avg[at,inv] * counts[inv] / np.maximum(1,counts[inv]-1)
    avg[at,inv] = np.inf
    nearest = avg.min(axis=1)
    scale = np.maximum(within,nearest)
    return float(np.divide(nearest-within,scale,out=np.zeros_like(scale),
                           where=(scale>0)&(counts[inv]>1)).mean())


class Inputs:
    def __init__(self, cfg, root):
        self.cfg = cfg
        if set(cfg) != {"state","district_count","units","county_column","manual_edges","reference_plans"}:
            raise ValueError("State config contains unsupported fields")
        self.k = cfg["district_count"]
        refs = cfg["reference_plans"]
        if not refs or len(set(refs)) != len(refs):
            raise ValueError("Reference inventory incomplete")
        control = json.loads((root / "controls.json").read_text())
        inventory = control["reference_plans_current_first"]
        if refs == ["@current","@prior_if_redrawn"]:
            refs = inventory
        if (not refs or len(set(refs)) != len(refs) or control["mid_decade_redraw"] != (len(refs)>1)
                or control["verified_manual_edges"] != cfg["manual_edges"]):
            raise ValueError("Incomplete plan history or unverified topology corrections")
        if inventory != refs or control["state"] != cfg["state"]:
            raise ValueError("Official plan history differs from config")
        files = control["files"]
        required = {cfg["units"], "rook.csv", "points.gpkg"}
        for key in ("census", *P["elections"], "plan_history", "topology"):
            evidence = control["sources"][key]
            if not evidence["url"].startswith("https://"):
                raise ValueError("Missing source URL")
            required.add(evidence["file"])
        if not required.issubset(files) or any(digest(root / name) != pin for name,pin in files.items()):
            raise ValueError("Missing or changed source file")
        self.hashes = {**files, "controls.json":digest(root/"controls.json")}
        u = gpd.read_file(root / cfg["units"], layer="units").set_index("unit_id",verify_integrity=True).sort_index()
        if not all(isinstance(x,str) and x for x in u.index) or u[cfg["county_column"]].isna().any():
            raise ValueError("Incomplete unit or county identifiers")
        self.ids = list(u.index)
        self.pop = u.population.to_numpy(dtype=float)
        if not whole(u.population) or self.pop.sum() != control["census_population"] or self.pop.sum() <= 0:
            raise ValueError("Resident population reconciliation failed")
        self.ideal = self.pop.sum() / self.k
        self.votes = {}
        for race in P["elections"]:
            cols = [f"{race}_{party}" for party in ("D","R")]
            for col in cols:
                if not whole(u[col]) or abs(int(u[col].sum())-control["certified_votes"][col]) > P["vote_tolerance"]:
                    raise ValueError(f"Certified votes differ for {col}")
            self.votes[race] = u[cols].to_numpy(dtype=np.int64)
        graph = Graph()
        graph.add_nodes_from((i,{"population":int(pop)}) for i,pop in enumerate(self.pop))
        ix = {s:i for i,s in enumerate(self.ids)}
        edges = pd.read_csv(root/"rook.csv",dtype=str)
        for a,b in sorted(edges[["left","right"]].itertuples(index=False,name=None)):
            if a == b or graph.has_edge(ix[a],ix[b]):
                raise ValueError("Invalid or duplicate rook edge")
            graph.add_edge(ix[a],ix[b])
        for edge in cfg["manual_edges"]:
            a,b = ix[edge["left"]],ix[edge["right"]]
            if a == b or not edge["evidence"] or graph.has_edge(a,b):
                raise ValueError("Invalid manual edge")
            graph.add_edge(a,b)
        if not nx.is_connected(graph):
            raise ValueError("Disconnected graph")
        self.graph = graph
        self.counties = u[cfg["county_column"]].to_numpy()
        self.refs = {}
        self.deviations = {}
        for ref in refs:
            if u[ref].isna().any() or u[ref].nunique() != self.k:
                raise ValueError(f"Incomplete assignment for {ref}")
            labels = pd.factorize(u[ref],sort=True)[0]
            if not all(nx.is_connected(graph.subgraph(np.flatnonzero(labels == j))) for j in range(self.k)):
                raise ValueError(f"Disconnected reference {ref}")
            self.refs[ref] = labels
            self.deviations[ref] = self.deviation(labels)
        west,south,east,north = u.to_crs(4326).total_bounds
        projection = f"+proj=laea +lat_0={(south+north)/2} +lon_0={(west+east)/2} +datum=WGS84 +units=m"
        self.geometry = u.to_crs(projection).geometry.to_numpy()
        if not shapely.is_valid(self.geometry).all() or not (shapely.area(self.geometry)>0).all():
            raise ValueError("Invalid unit geometry")
        pts = gpd.read_file(root/"points.gpkg",layer="points").set_index("point_id",verify_integrity=True).sort_index()
        if not whole(pts.population) or not pts.geom_type.eq("Point").all():
            raise ValueError("Invalid point support")
        self.point_units = np.array([ix[s] for s in pts.unit_id])
        self.mass = pts.population.to_numpy()
        if not np.array_equal(np.bincount(self.point_units,weights=self.mass,minlength=len(u)),self.pop):
            raise ValueError("Population points do not reproduce units")
        pts = pts.to_crs(projection)
        self.xy = np.column_stack([pts.geometry.x,pts.geometry.y])
        self.radius = np.sqrt(np.average(((self.xy-np.average(self.xy,axis=0,weights=self.mass))**2).sum(axis=1),weights=self.mass))
        if not np.isfinite(self.radius) or self.radius <= 0:
            raise ValueError("Invalid population support")
        draws = np.random.default_rng(P["silhouette_seed"]).choice(len(pts),P["silhouette_size"],p=self.mass/self.mass.sum())
        self.sample_units = self.point_units[draws]
        self.distances = cdist(self.xy[draws],self.xy[draws])
        self.pp_floor = min(self.pp(x) for x in self.refs.values())
        self.split_cap = max(self.splits(x) for x in self.refs.values())

    def deviation(self, labels):
        return float(np.max(np.abs(np.bincount(labels,weights=self.pop,minlength=self.k)/self.ideal-1)))

    def splits(self, labels):
        occupied = self.pop > 0
        groups = pd.Series(labels[occupied]).groupby(self.counties[occupied])
        return int(groups.nunique().gt(1).sum())

    @lru_cache(maxsize=2048)
    def pp_one(self, members):
        geom = shapely.union_all(self.geometry[list(members)])
        return 4 * math.pi * geom.area / geom.length**2

    def pp(self, labels):
        return float(np.mean([self.pp_one(tuple(np.flatnonzero(labels==j))) for j in range(self.k)]))

    def feasible(self, labels, tier):
        if self.deviation(labels) > P["epsilon"] + 1e-12:
            return False
        return ((tier != "compactness" or self.pp(labels) >= self.pp_floor)
                and (tier != "counties" or self.splits(labels) <= self.split_cap))

    def score(self, labels):
        out = {}
        for race, votes in self.votes.items():
            counts = [np.bincount(labels,weights=col).astype(int) for col in votes.T]
            for key,v in election(*counts).items():
                out[f"{race}.{key}"] = v
        district = labels[self.point_units]
        centers = np.stack([np.average(self.xy[district==j],axis=0,weights=self.mass[district==j]) for j in range(self.k)])
        distances = np.linalg.norm(self.xy-centers[district],axis=1)
        sample = labels[self.sample_units]
        if len(set(sample)) != self.k:
            raise ValueError("Sample omits a district")
        out.update(mean_distance_km=np.average(distances,weights=self.mass)/1000,
                   normalized_rms_radius=np.sqrt(np.average(distances**2,weights=self.mass))/self.radius,
                   population_silhouette=silhouette(self.distances,sample),
                   mean_polsby_popper=self.pp(labels))
        return out


def election(dem, rep):
    share = Fraction(int(sum(dem)),int(sum(dem)+sum(rep)))
    tips = []
    for d,r in zip(map(int,dem),map(int,rep)):
        if d+r == 0:
            raise ValueError("District has no two-party votes")
        tips.append(share*Fraction(d+r,2*d) if d>=r else 1-(1-share)*Fraction(d+r,2*r))
    tips.sort()
    lo,hi = (Fraction(str(x))/100 for x in P["swing_range_percent"])
    width = Fraction(str(P["swing_window_pp"]))/100
    starts = {lo,hi-width,*(min(t,hi-width) for t in tips if lo<=t<hi)}
    return dict(observed_seats=int((dem>rep).sum()),parity_seats=sum(t<Fraction(1,2) for t in tips),
                majority_threshold_pct=float(100*tips[len(tips)//2]),
                max_gain_1_5pp=max(sum(start<=t<start+width for t in tips) for start in starts))
