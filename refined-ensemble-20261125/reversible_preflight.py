"""Derive a fixed upper bound on balanced tree cuts for refined Texas."""

import argparse
from collections import Counter
from fractions import Fraction
import hashlib
from importlib.metadata import version
from pathlib import Path
import json
import math
import random
import time

import geopandas as gpd
from gerrychain import Graph, Partition
from gerrychain.proposals import reversible_recom
from gerrychain.tree import find_balanced_edge_cuts_memoization
import networkx as nx

from run import pinned, sha


def cut_bound(graph, populations, lower, upper):
    if lower <= 0 or upper < lower or 2 * upper >= 3 * lower:
        raise ValueError("The two balanced sides must have positive, nearly equal populations")
    if set(graph) != populations.keys() or any(pop < 0 for pop in populations.values()):
        raise ValueError("Expected a nonnegative population for every vertex")
    # Balanced edges form a path. Between its two end edges, the
    # intervening vertices have total population at most this budget.
    budget = 2 * (upper - lower)
    light = graph.subgraph(node for node, pop in populations.items() if pop <= budget)
    bound = 1
    for component in nx.connected_components(light):
        remaining = budget
        interior = 0
        for population in sorted(populations[node] for node in component):
            remaining -= population
            if remaining < 0:
                break
            interior += 1
        bound = max(bound, interior + 1)
    return min(bound, len(graph) - 1), budget


def pilot(graph, assignment, ideal, lower, upper, bound, seed, attempts):
    random.seed(seed)
    current = Partition(graph, assignment)
    initial = frozenset(current.parts.values())
    observed = Counter()
    trace_hash = hashlib.sha256()
    trace_hash.update(json.dumps(sorted(current.assignment.mapping.items())).encode() + b"\n")
    move_probabilities = []

    def record_cuts(populated_tree, **kwargs):
        cuts = find_balanced_edge_cuts_memoization(populated_tree, **kwargs)
        observed[len(cuts)] += 1
        if cuts:
            merged = graph.subgraph(populated_tree.graph.nodes)
            for cut in cuts:
                block = cut.subset
                if block in current.parts.values():
                    continue
                seam = sum((a in block) != (b in block) for a, b in merged.edges)
                # Uniform choice among the cuts cancels the cut count
                # in the implementation's acceptance probability.
                move_probabilities.append(1 / (bound * seam))
        return cuts

    started = time.monotonic()
    same_partition_relabels = 0
    distinct_moves = 0
    visited = {initial}
    for _ in range(attempts):
        proposal = reversible_recom(current, "TOTPOP", float(ideal), .001,
                                    balance_edge_fn=record_cuts, M=bound, repeat_until_valid=False)
        if proposal is current:
            trace_hash.update(b"H\n")
            continue
        plan = frozenset(proposal.parts.values())
        if plan == frozenset(current.parts.values()):
            same_partition_relabels += 1
        else:
            distinct_moves += 1
        for nodes in plan:
            population = sum(graph.nodes[node]["TOTPOP"] for node in nodes)
            if not lower <= population <= upper or not nx.is_connected(graph.subgraph(nodes)):
                raise ValueError("Accepted pilot plan is outside the matched feasible set")
        visited.add(plan)
        trace_hash.update(json.dumps(sorted(proposal.assignment.mapping.items())).encode() + b"\n")
        proposal.parent = None
        current = proposal
    return {
        "seed": seed,
        "attempts": attempts,
        "elapsed_seconds": time.monotonic() - started,
        "immediate_self_loops": attempts - sum(observed.values()),
        "trees_without_a_balanced_cut": observed[0],
        "balanced_cut_histogram": dict(sorted(observed.items())),
        "accepted_label_only_changes": same_partition_relabels,
        "accepted_unlabeled_moves": distinct_moves,
        "distinct_unlabeled_plans_including_start": len(visited),
        "nontrivial_balanced_cuts_observed": len(move_probabilities),
        "estimated_move_probability_per_attempt": math.fsum(move_probabilities) / attempts,
        "trace_sha256": trace_hash.hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pilot-attempts", type=int)
    args = parser.parse_args()
    if args.pilot_attempts is not None and args.pilot_attempts < 1:
        parser.error("--pilot-attempts must be positive")
    receipt = pinned()
    data = gpd.read_file(receipt["candidate_path"], layer="precincts")
    counts = data.TOTPOP.astype(int)
    if not counts.eq(data.TOTPOP).all():
        raise ValueError("Expected integral Census populations")
    districts = data.CONG_DIST.nunique()
    if districts != 38 or data.CONG_DIST_2021.nunique() != districts:
        raise ValueError("Expected both enacted 38-district starting maps")
    graph = Graph.from_geodataframe(data, adjacency="rook")
    if (len(graph), graph.number_of_edges()) != (10228, 28150):
        raise ValueError("Graph differs from the refined campaign")
    ideal = Fraction(int(counts.sum()), districts)
    epsilon = Fraction(1, 1000)
    lower, upper = math.ceil(ideal * (1 - epsilon)), math.floor(ideal * (1 + epsilon))
    bound, budget = cut_bound(graph, counts.to_dict(), lower, upper)
    total_pairs = districts ** 2
    result = {
        "candidate_sha256": receipt["candidate_sha256"],
        "versions": {package: version(package) for package in ("gerrychain", "geopandas", "networkx")},
        "sampler_source_sha256": sha(Path(reversible_recom.__code__.co_filename)),
        "cut_source_sha256": sha(Path(find_balanced_edge_cuts_memoization.__code__.co_filename)),
        "nodes": len(graph),
        "edges": graph.number_of_edges(),
        "districts": districts,
        "state_population": int(counts.sum()),
        "epsilon": str(epsilon),
        "inclusive_integer_district_population_range": [lower, upper],
        "max_interior_path_population": budget,
        "balanced_cut_bound_M": bound,
        "initial_pair_selection": {},
    }
    if args.pilot_attempts:
        result["engineering_pilot"] = {}
    for column, seed in (("CONG_DIST_2021", 62191), ("CONG_DIST", 62333)):
        labels = data[column]
        populations_by_district = counts.groupby(labels).sum()
        if not populations_by_district.between(lower, upper).all():
            raise ValueError(f"Infeasible starting map in {column}")
        pairs = {(labels.at[a], labels.at[b]) for a, b in graph.edges if labels.at[a] != labels.at[b]}
        pairs |= {(b, a) for a, b in pairs}
        result["initial_pair_selection"][column] = {
            "total_ordered_pairs": total_pairs,
            "adjacent_ordered_pairs": len(pairs),
            "fraction_immediate_self_loops": 1 - len(pairs) / total_pairs,
        }
        if args.pilot_attempts:
            result["engineering_pilot"][column] = pilot(
                graph, labels.astype(int).to_dict(), ideal, lower, upper, bound, seed, args.pilot_attempts)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
