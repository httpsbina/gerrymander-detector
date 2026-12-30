"""Compare native county-capped ReCom with a three-district proposal mixture."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from importlib.metadata import version
import json
from pathlib import Path
import pickle
import random
import time

import geopandas as gpd
from gerrychain import Graph, Partition
from gerrychain.constraints import contiguous, within_percent_of_ideal_population
from gerrychain.proposals import recom
from gerrychain.tree import (
    BalanceError,
    PopulationBalanceError,
    ReselectException,
    bipartition_tree,
    random_spanning_tree,
    recursive_tree_part,
)
from gerrychain.updaters import Tally, cut_edges
import networkx as nx

from run import HERE, pinned, selected, sha

EPSILON = .001
TRIPLE_PROBABILITY = .35


def ordered_tree(graph, county_aware=False):
    ordered = nx.Graph()
    ordered.add_nodes_from((n, dict(graph.nodes[n])) for n in sorted(graph))
    ordered.add_edges_from(sorted(tuple(sorted(edge)) for edge in graph.edges))
    surcharge = {"COUNTY_FIPS": 1.0} if county_aware else None
    return random_spanning_tree(ordered, region_surcharge=surcharge)


def triple_proposal(partition, ideal):
    labels = partition.assignment.mapping
    edges = tuple(sorted(partition["cut_edges"]))
    pair = {labels[n] for n in random.choice(edges)}
    neighbors = sorted({labels[b] if labels[a] in pair else labels[a]
                        for a, b in edges if (labels[a] in pair) != (labels[b] in pair)})
    if not neighbors:
        return partition
    districts = sorted(pair | {random.choice(neighbors)})
    random.shuffle(districts)
    nodes = set().union(*(partition.parts[d] for d in districts))
    try:
        flips = recursive_tree_part(
            partition.graph.subgraph(nodes), districts, ideal, "TOTPOP", EPSILON,
            node_repeats=2, method=partial(
                bipartition_tree, spanning_tree_fn=partial(ordered_tree, county_aware=True),
                max_attempts=16, allow_pair_reselection=True,
            ),
        )
    except (BalanceError, PopulationBalanceError, ReselectException):
        return partition
    return partition.flip(flips)


def split_set(labels, populated_counties):
    first = {}
    split = set()
    for node, county in populated_counties:
        label = labels[node]
        if label != first.setdefault(county, label):
            split.add(county)
    return frozenset(split)


def pilot(graph, assignment, cap, seed, attempts, arm):
    random.seed(seed)
    current = Partition(graph, assignment, updaters={"population": Tally("TOTPOP", alias="population"),
                                                       "cut_edges": cut_edges})
    ideal = sum(current["population"].values()) / len(current)
    balanced = within_percent_of_ideal_population(current, EPSILON)
    if not balanced(current) or any(not nx.is_connected(graph.subgraph(nodes))
                                   for nodes in current.parts.values()):
        raise ValueError("Infeasible pilot start")
    populated = [(n, graph.nodes[n]["COUNTY_FIPS"]) for n in graph
                 if graph.nodes[n]["TOTPOP"] > 0]
    native = partial(recom, pop_col="TOTPOP", pop_target=ideal, epsilon=EPSILON, node_repeats=2,
                     method=partial(bipartition_tree, spanning_tree_fn=ordered_tree,
                                    max_attempts=1000, allow_pair_reselection=True))
    mask = split_set(current.assignment.mapping, populated)
    if len(mask) > cap:
        raise ValueError("Pilot start exceeds county cap")
    first_mask = mask
    profiles = [mask]
    seen = {mask}
    counts = Counter()
    start = time.monotonic()
    for step in range(1, attempts + 1):
        triple = arm == "mixture" and random.random() < TRIPLE_PROBABILITY
        counts["triple_attempts"] += triple
        proposal = triple_proposal(current, ideal) if triple else native(current)
        if proposal is current:
            counts["proposal_holds"] += 1
        else:
            proposed = split_set(proposal.assignment.mapping, populated)
            if not balanced(proposal) or not contiguous(proposal):
                counts["infeasible_proposals"] += 1
            elif len(proposed) > cap:
                counts["county_rejections"] += 1
            else:
                counts["split_set_changes"] += proposed != mask
                counts["triple_split_set_changes"] += triple and proposed != mask
                counts["at_cap_swaps"] += len(proposed) == len(mask) == cap and proposed != mask
                current, mask = proposal, proposed
                current.parent = None
        counts["states_at_cap"] += len(mask) == cap
        seen.add(mask)
        if step % 100 == 0:
            profiles.append(mask)
    elapsed = time.monotonic() - start
    return {"seed": seed, "arm": arm, "attempts": attempts, **counts,
            "distinct_split_sets": len(seen), "terminal_split_count": len(mask),
            "terminal_distance_from_start": len(first_mask ^ mask),
            "archive_intervals_with_change": sum(a != b for a,b in zip(profiles, profiles[1:])),
            "archived_split_sets": [sorted(x) for x in profiles],
            "seconds": elapsed, "split_set_changes_per_hour": 3600 * counts["split_set_changes"] / elapsed}


def run_pair(job):
    _, cohort, _, seed, start, attempts = job
    pin = pinned()
    folder = HERE / "campaign" / "counties" / cohort / str(seed) / f"segment-{start-1000:08d}-{start:08d}"
    receipt = json.loads((folder / "segment.json").read_text())
    checkpoint = folder / receipt["terminal"]
    digest = sha(checkpoint)
    if (digest, receipt["timeline_id"], receipt["end"]) != (
            receipt["terminal_sha256"], ["counties", cohort, seed], start):
        raise ValueError("Pilot start receipt mismatch")
    with checkpoint.open("rb") as file:
        cp = pickle.load(file)
    if (cp["seed"], cp["next_step"], cp["provenance"]["runner_sha256"]) != (
            seed, start, pin["runner_sha256"]):
        raise ValueError("Pilot checkpoint identity mismatch")
    data = gpd.read_file(pin["candidate_path"], layer="precincts", columns=["TOTPOP", "COUNTY_FIPS"])
    graph = Graph.from_geodataframe(data, adjacency="rook")
    if (len(graph), graph.number_of_edges()) != (10228, 28150):
        raise ValueError("Pilot graph does not match production")
    # Alternate order across seeds so runtime drift does not favor one arm.
    arms = ("native", "mixture") if seed % 2 else ("mixture", "native")
    return [{"cohort": cohort, "source_checkpoint_sha256": digest, "source_checkpoint": str(checkpoint),
             **pilot(graph, cp["assignment"], pin["county_cap"], seed, attempts, arm)} for arm in arms]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=int, default=105000)
    parser.add_argument("--attempts", type=int, default=400)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    if args.start < 1000 or args.start % 1000 or args.attempts < 100 or args.attempts % 100:
        parser.error("Use a committed 1,000-state start and a positive multiple of 100 attempts")
    if args.output.exists():
        parser.error("Choose a fresh pilot output")
    jobs = [(*job, args.start, args.attempts) for job in selected(("counties",))
            if job[3] in (21391, 21392, 23331, 23332)]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = [result for pair in pool.map(run_pair, jobs) for result in pair]
    pin = pinned()
    with args.output.open("x") as file:
        json.dump({"status": "exploratory_different_transition_rule", "start": args.start,
                   "county_cap": pin["county_cap"], "epsilon": EPSILON,
                   "triple_probability": TRIPLE_PROBABILITY, "input_sha256": pin["candidate_sha256"],
                   "code_sha256": sha(Path(__file__)), "gerrychain": version("gerrychain"),
                   "results": results}, file, indent=2, allow_nan=False)
        file.write("\n")
