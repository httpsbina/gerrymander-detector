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

from perimeters import DistrictShapes
from vote_reconciliation import reconcile, write_adjustments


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


def passing(frame):
    f = P["thresholds"]
    values = frame[["rhat", "bulk_ess", "tail_ess"]]
    ordinary = (np.isfinite(values).all(axis=1) & values.rhat.gt(0) & values.rhat.lt(f["rhat_lt"])
                & values.bulk_ess.ge(f["bulk_ess_min"]) & values.tail_ess.ge(f["tail_ess_min"]))
    return frame.classification.eq("degenerate") | (frame.classification.eq("varying") & ordinary)


def projected_failures(step, frame):
    if step < P["stall_min_steps"]:
        return set()
    failures = set()
    for field in ("bulk_ess", "tail_ess"):
        floor = P["thresholds"][field + "_min"]
        ess = frame[field]
        slow = (frame.classification.eq("varying") & np.isfinite(ess) & ess.ge(0)
                & ess.lt(floor) & (ess * P["step_cap"] / step).lt(floor))
        failures.update((metric, field) for metric in frame.index[slow])
    return failures


def decide(history):
    if not history or [s for s,_ in history] != schedule()[:len(history)]:
        raise ValueError("Missing or off-schedule checkpoint")
    for _, frame in history:
        if sorted(frame.index) != sorted(metrics()):
            raise ValueError("Incomplete or duplicate statistics")
    step, frame = history[-1]
    count = int(passing(frame).sum())
    recent = history[-P["confirmation_checks"]:]
    confirmed = len(recent) == P["confirmation_checks"] and all(passing(f).all() for _,f in recent)
    window = history[-P["stall_projection_checks"]:]
    slow = set.intersection(*(projected_failures(s,f) for s,f in window)) if len(window)==P["stall_projection_checks"] else set()
    if confirmed:
        status = "frozen"
    elif step == P["step_cap"]:
        status = "did not converge"
    elif slow:
        status = "stalled"
    else:
        status = "awaiting confirmation" if count == len(metrics()) else "running"
    return status, count, sorted(slow)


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


def reference_warnings(graph, units, ref, exceptions=()):
    """Check the published assignment without adding edges to the sampling graph."""
    warnings = []
    for district, group in units.groupby(ref):
        parts = list(nx.connected_components(graph.subgraph(group.index)))
        if len(parts) == 1:
            continue
        components = nx.Graph()
        components.add_nodes_from(range(len(parts)))
        polygons = [shapely.union_all(group.loc[sorted(ids)].geometry.array) for ids in parts]
        contacts = []
        for i, polygon in enumerate(polygons):
            for j in range(i):
                contact = polygon.intersection(polygons[j])
                if not contact.is_empty and shapely.get_dimensions(contact) == 0:
                    components.add_edge(i,j)
                    contacts.append(contact.wkt)
        if not nx.is_connected(components):
            component_hashes=sorted(hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest() for ids in parts)
            match=next((rule for rule in exceptions if rule["plan"]==ref and rule["district"]==str(district)
                        and rule["component_hashes"]==component_hashes),None)
            if match is None:raise ValueError(f"Disconnected reference district {district} in {ref}")
            warnings.append(dict(district=str(district),reason="approved enacted split",components=len(parts),
                                 component_hashes=component_hashes))
            continue
        warnings.append(dict(district=str(district), rook_components=len(parts), point_contacts=contacts))
    return warnings


class Inputs:
    def __init__(self, cfg, root, *, geography_only=False):
        self.cfg = cfg
        if set(cfg)-{"reference_exceptions"} != {"state","district_count","units","county_column","manual_edges","reference_plans","population_source"}:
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
        for key in ("census", *([] if geography_only else P["elections"]), "plan_history", "topology"):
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
        self.reconciliation = reconcile_population(cfg, control, u, root)
        self.ideal = self.pop.sum() / self.k
        self.votes = {}
        if not geography_only:
            self.votes, vote_report = reconcile_votes(cfg, control, u, root)
            self.reconciliation["votes"] = vote_report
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
        self.reference_warnings = {}
        named_graph = nx.relabel_nodes(graph, dict(enumerate(self.ids)))
        for ref in refs:
            if u[ref].isna().any() or u[ref].nunique() != self.k:
                raise ValueError(f"Incomplete assignment for {ref}")
            labels = pd.factorize(u[ref],sort=True)[0]
            self.reference_warnings[ref] = reference_warnings(named_graph,u,ref,cfg.get("reference_exceptions",[]))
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
        self.resident_pop = resident_unit_counts(control, u).to_numpy()
        if not np.array_equal(np.bincount(self.point_units,weights=self.mass,minlength=len(u)),self.resident_pop):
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
        occupied = self.resident_pop > 0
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
        return self.tier_feasible(labels, tier)

    def audit_assignment(self, labels):
        if len(labels) != len(self.ids) or set(labels) != set(range(self.k)):
            raise ValueError("Incomplete checkpoint assignment")
        if self.deviation(labels) > P["epsilon"] + 1e-12:
            raise ValueError("Checkpoint exceeds population tolerance")
        for district in range(self.k):
            if not nx.is_connected(self.graph.subgraph(np.flatnonzero(labels == district))):
                raise ValueError(f"Disconnected checkpoint district {district}")

    def tier_feasible(self, labels, tier):
        return ((tier != "compactness" or self.pp(labels) >= self.pp_floor)
                and (tier != "counties" or self.splits(labels) <= self.split_cap))

    def score(self, labels):
        previous = getattr(self, "_score_labels", None)
        if previous is None:
            if not hasattr(self, "_shapes"):
                self._shapes = DistrictShapes(self.geometry)
            changed = range(self.k)
            self._geo = np.empty((self.k, 3))
            self._averages = np.empty((len(self.sample_units), self.k))
            self._district_votes = {race: np.empty((self.k, 2), dtype=float) for race in self.votes}
        else:
            changed_units = previous != labels
            if not changed_units.any():
                return self._scores.copy()
            changed = np.union1d(previous[changed_units], labels[changed_units])

        point_labels = labels[self.point_units]
        sample = labels[self.sample_units]
        counts = np.bincount(sample, minlength=self.k)
        if not counts.all():
            raise ValueError("Sample omits a district")
        for district in changed:
            members = np.flatnonzero(labels == district)
            for race, votes in self.votes.items():
                self._district_votes[race][district] = votes[members].sum(axis=0)
            mask = point_labels == district
            weights = self.mass[mask]
            points = self.xy[mask]
            center = np.average(points, axis=0, weights=weights)
            distances = np.linalg.norm(points - center, axis=1)
            self._geo[district] = (np.dot(distances, weights), np.dot(distances**2, weights),
                                   self._shapes.compactness(labels, district))
            self._averages[:, district] = self.distances[:, sample == district].mean(axis=1)

        # A changed district can be the nearest alternative for points anywhere statewide.
        at = np.arange(len(sample))
        within = self._averages[at, sample] * counts[sample] / np.maximum(1, counts[sample] - 1)
        alternatives = self._averages.copy()
        alternatives[at, sample] = np.inf
        nearest = alternatives.min(axis=1)
        scale = np.maximum(within, nearest)
        silhouette_values = np.divide(nearest - within, scale, out=np.zeros_like(scale),
                                      where=(scale > 0) & (counts[sample] > 1))
        total = self.mass.sum()
        scores = dict(mean_distance_km=self._geo[:, 0].sum()/total/1000,
                      normalized_rms_radius=np.sqrt(self._geo[:, 1].sum()/total)/self.radius,
                      population_silhouette=silhouette_values.mean(),
                      mean_polsby_popper=self._geo[:, 2].mean())
        for race, votes in self._district_votes.items():
            for key, value in election(*votes.T).items():
                scores[f"{race}.{key}"] = value
        self._score_labels = labels.copy()
        self._scores = scores
        return scores.copy()

    def score_full(self, labels):
        out = {}
        for race, votes in self.votes.items():
            counts = np.stack([votes[labels==j].sum(axis=0) for j in range(self.k)]).T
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
    dfrac = [Fraction(str(v)) for v in dem]
    rfrac = [Fraction(str(v)) for v in rep]
    if not sum(dfrac)+sum(rfrac):
        raise ValueError("No statewide two-party votes")
    share = sum(dfrac) / (sum(dfrac) + sum(rfrac))
    tips = []
    for d,r in zip(dfrac,rfrac):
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


def resident_unit_counts(control, units):
    return units.pl94_population if control["population_basis"] == "official_prison_adjusted" else units.population


def reconcile_population(cfg, control, units, root):
    source = control["population_basis"]
    permitted = cfg["population_source"]
    if source not in ("PL94_171_2020","official_prison_adjusted") or permitted not in (source,"official_congressional_inventory"):
        raise ValueError("Congressional population basis mismatch")
    if control["sources"]["census"]["dataset"] != "2020_PL94_171_P1_total":
        raise ValueError("Require PL 94-171 P1 resident control")
    official = pd.read_csv(root/control["sources"]["census"]["file"], dtype={"state":str}).set_index("state",verify_integrity=True)
    if cfg["state"] not in official.index or official.at[cfg["state"],"P1_001N"] != control["pl94_resident_total"]:
        raise ValueError("Pinned PL 94-171 state control differs")
    raw = units.population if source=="PL94_171_2020" else units.pl94_population
    if not whole(raw) or int(raw.sum()) != control["pl94_resident_total"] or raw.sum() <= 0:
        raise ValueError("PL 94-171 resident population reconciliation failed")
    if source=="official_prison_adjusted":
        evidence = control["sources"]["adjusted_population"]
        name = evidence["file"]
        if name not in control["files"] or not evidence["url"].startswith("https://"):
            raise ValueError("Missing official congressional adjustment source")
        approved = pd.read_csv(root/name,dtype={"unit_id":str}).set_index("unit_id",verify_integrity=True).sort_index()
        if not approved.index.equals(units.index) or not np.array_equal(approved.adjusted_population, units.population):
            raise ValueError("Adjusted congressional unit counts differ")
    if not whole(units.population) or units.population.sum()<=0 or int(units.population.sum())!=control["congressional_population_total"]:
        raise ValueError("Congressional population reconciliation failed")
    return {"population_basis":source,"pl94_resident_total":int(raw.sum()),
            "congressional_total":int(units.population.sum()),"net_adjustment":int(units.population.sum()-raw.sum())}


def source_file(control, root, key):
    evidence = control["sources"][key]
    if evidence["file"] not in control["files"] or not evidence["url"].startswith("https://"):
        raise ValueError(f"Missing pinned {key} evidence")
    return root/evidence["file"]


def raw_blocks(control,root):
    return pd.read_csv(source_file(control,root,"block_votes"),dtype={"block":str,"unit_id":str,"county":str},
                       float_precision="round_trip").set_index("block")


def validate_roster(control,root,blocks):
    roster = pd.read_csv(source_file(control,root,"resident_blocks"),dtype={"block":str}).set_index("block",verify_integrity=True)
    if (not blocks.index.is_unique or set(roster.index)!=set(blocks.index) or not whole(roster.population)
            or not roster.population.reindex(blocks.index).eq(blocks.population).all()):
        raise ValueError("Block inventory or resident counts differ from census block roster")
    if (HERE/"states"/(control["state"]+".json")).exists():
        if not blocks.index.str.fullmatch(r"\d{15}").all() or not blocks.county.eq(blocks.index.str[:5]).all():
            raise ValueError("Block GEOID differs from reporting county FIPS")


def apply_registration_zeros(control,root,blocks):
    from registration_zero import apply
    rule = P["registration_zero"]
    if control["state"] != rule["state"]:
        return blocks, []
    paths = {}
    for key, pin in rule["source_sha256"].items():
        path = source_file(control,root,"registration_zero_"+key)
        if digest(path) != pin:
            raise ValueError(f"Unexpected registration-zero evidence for {key}")
        paths[key] = path
    def counts(key):
        return pd.read_csv(paths[key],usecols=["BLOCK20","TOTREG_R"],dtype={"BLOCK20":str}).set_index("BLOCK20",verify_integrity=True).TOTREG_R
    converted = pd.Index(pd.read_csv(paths["conversion"],usecols=["BLOCK_KEY"],dtype=str).BLOCK_KEY.unique())
    fields = [rule["election"]+"_"+party for party in ("D","R")]
    return apply(blocks,counts("registration"),counts("voters"),converted,fields)


def county_calibration(control,root,blocks):
    fields = [f"{race}_{party}" for race in P["elections"] for party in ("D","R")]
    returns = pd.read_csv(source_file(control,root,"county_returns"),dtype={"county":str}).set_index("county")
    blocks, registration_fills = apply_registration_zeros(control,root,blocks)
    placement = []
    if "documented_corrections" in control["sources"]:
        from documented_placement import apply_records
        def evidence(key):
            path = source_file(control,root,key)
            if digest(path) != control["files"][control["sources"][key]["file"]]:
                raise ValueError(f"Changed documented placement evidence: {key}")
            return path
        records = pd.read_csv(evidence("documented_corrections"),dtype={"county":str})
        for key in records.evidence.unique():
            evidence(key)
        support = pd.DataFrame()
        if records.kind.eq("precinct").any():
            support = pd.read_csv(evidence("documented_block_support"),dtype={"block":str,"county":str})
        blocks, placement = apply_records(blocks,records,support,fields)
    if "statewide_only" in control["sources"]:
        from statewide_only import calibrate
        categories=pd.read_csv(source_file(control,root,"statewide_only")).set_index("field",verify_integrity=True)
        adjusted,ledger=calibrate(blocks,returns,control["certified_votes"],categories,P["vote_gate"],fields)
    else:
        adjusted, ledger = reconcile(blocks,returns,control["certified_votes"],P["vote_gate"],fields)
    if ledger["flags"]:
        raise ValueError("\n".join(ledger["flags"]))
    ledger["documented_placement"] = placement
    ledger["registration_zero_blocks"] = registration_fills
    return adjusted,ledger


def validate_unit_mapping(cfg,control,units,blocks):
    county = units[cfg["county_column"]].astype(str)
    errors=[]
    if set(blocks.unit_id)!=set(units.index) or not blocks.unit_id.map(county).eq(blocks.county).all():
        errors.append("Block to unit or county coverage differs")
    population = pd.to_numeric(blocks.population,errors="coerce")
    raw_unit_pop = units.population if control["population_basis"]=="PL94_171_2020" else units.pl94_population
    if not whole(population) or not population.groupby(blocks.unit_id).sum().reindex(units.index).eq(raw_unit_pop).all():
        errors.append("Block resident population differs from unit counts")
    if errors:raise ValueError("\n".join(errors))


def reconcile_votes(cfg, control, units, root, ledger_path=None):
    blocks=raw_blocks(control,root)
    validate_roster(control,root,blocks)
    validate_unit_mapping(cfg,control,units,blocks)
    adjusted,ledger=county_calibration(control,root,blocks)
    if ledger_path is not None:
        write_adjustments(ledger_path,blocks,adjusted)
    by_unit = adjusted.groupby(blocks.unit_id).sum().loc[units.index]
    return {r:by_unit[[r+"_D",r+"_R"]].to_numpy() for r in P["elections"]},ledger
