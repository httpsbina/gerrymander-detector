"""Measure local feasibility of separate compactness and county-split screens."""

import argparse
from functools import partial
import json
from pathlib import Path
import random

from gerrychain import GeographicPartition, Graph
from gerrychain.constraints import contiguous, within_percent_of_ideal_population
from gerrychain.metrics import polsby_popper
from gerrychain.proposals import recom
from gerrychain.tree import bipartition_tree, random_spanning_tree
from gerrychain.updaters import Tally
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd

from inputs import HERE, checked, sha

SEEDS = {"CONG_DIST_2021": 21391, "CONG_DIST": 23331}


def canonical_tree(graph):
    ordered = nx.Graph()
    ordered.add_nodes_from((node, dict(graph.nodes[node])) for node in sorted(graph.nodes))
    ordered.add_edges_from(sorted(tuple(sorted(edge)) for edge in graph.edges))
    return random_spanning_tree(ordered)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    source = HERE / "refined_candidate"
    receipt = json.loads((source / "provenance.json").read_text())
    frame = gpd.read_file(checked(source / "refined_tx_parts.gpkg", receipt["candidate_sha256"]),
                          layer="precincts")
    graph = Graph.from_geodataframe(frame, adjacency="rook")
    partitions = {col: GeographicPartition(graph, assignment=col,
                                           updaters={"population": Tally("TOTPOP", alias="population")})
                  for col in SEEDS}
    populated = frame.TOTPOP > 0
    county = frame.COUNTY_FIPS.loc[populated].to_numpy()
    nodes = frame.index[populated]

    def county_splits(partition):
        leaves = pd.DataFrame({"county": county, "district": [partition.assignment[i] for i in nodes]})
        return int((leaves.groupby("county").district.nunique() > 1).sum())

    def mean_pp(partition):
        result = float(np.mean(list(polsby_popper(partition).values())))
        if not np.isfinite(result):
            raise ValueError("Nonfinite compactness")
        return result

    pp_floor = min(mean_pp(p) for p in partitions.values())
    county_cap = max(county_splits(p) for p in partitions.values())
    ideal = frame.TOTPOP.sum() / 38
    move = partial(recom, pop_col="TOTPOP", pop_target=ideal, epsilon=.001, node_repeats=2,
                   method=partial(bipartition_tree, spanning_tree_fn=canonical_tree,
                                  max_attempts=1000, allow_pair_reselection=True))
    rules = {"compactness": lambda p: mean_pp(p) >= pp_floor - 1e-12,
             "county_splits": lambda p: county_splits(p) <= county_cap}
    rows = []
    anchors = []
    for col, initial in partitions.items():
        anchors.append({"start": col, "mean_polsby_popper": mean_pp(initial), "split_counties": county_splits(initial)})
        pop = within_percent_of_ideal_population(initial, .001)
        for name, control in rules.items():
            if not control(initial):
                raise ValueError("Pilot policy excludes its anchor")
            current = initial
            random.seed(SEEDS[col])
            for step in range(1, 101):
                proposal = move(current)
                valid = bool(pop(proposal) and contiguous(proposal))
                policy = bool(valid and control(proposal))
                change = bool(policy and current["cut_edges"] != proposal["cut_edges"])
                if policy:
                    current = proposal
                rows.append({"start": col, "policy": name, "proposal": step,
                             "valid_population_and_contiguity": valid, "passes_constraint": policy,
                             "assignment_changed": change, "retained_mean_pp": mean_pp(current),
                             "retained_split_counties": county_splits(current)})
    args.output.mkdir()
    pd.DataFrame(rows).to_csv(args.output / "proposal_feasibility.csv", index=False)
    report = {"mean_polsby_popper_floor": pp_floor, "split_county_cap": county_cap,
              "historical_and_new_start_values": anchors, "seeds": SEEDS,
              "rule": "Set the compactness floor and county cap at the most restrictive values that include both enacted starts without inspecting "
                      "electoral scores. Count a county as split if its populated parts span multiple districts. "
                      "Count proposal feasibility on this graph. Retain rejected proposals as self-loops for this pilot. "
                      "A production sampler and its target distribution require separate validation.",
              "proposals_per_start_and_policy": 100, "candidate_sha256": receipt["candidate_sha256"],
              "scorer_sha256": sha(__file__),
              "output_sha256": {"proposal_feasibility.csv": sha(args.output / "proposal_feasibility.csv")}}
    (args.output / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
