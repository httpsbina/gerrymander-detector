"""Measure the pinned ReCom call on the isolated Texas fixture."""
import argparse
from collections import Counter
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import random
from time import perf_counter

import numpy as np
from gerrychain import Partition
from gerrychain.proposals import recom
from gerrychain.tree import bipartition_tree, random_spanning_tree, find_balanced_edge_cuts_memoization
from campaign import chain_start, seed
from protocol import P
from time_texas import inputs


def measure(steps):
    data, _ = inputs()
    random.seed(seed("TX","baseline",0))
    labels = chain_start(data,"baseline",0)
    times = Counter()
    counts = Counter()
    trees_per_move = []
    def tree(graph, region_surcharge=None):
        start = perf_counter()
        result = random_spanning_tree(graph, region_surcharge)
        times["tree"] += perf_counter()-start
        counts["tree"] += 1
        return result
    def cut(h, choice, one_sided_cut=False):
        start = perf_counter()
        result = find_balanced_edge_cuts_memoization(h,choice=choice,one_sided_cut=one_sided_cut)
        times["cut"] += perf_counter()-start
        counts["cut"] += 1
        return result
    method = partial(bipartition_tree,spanning_tree_fn=tree,balance_edge_fn=cut)
    assignments = hashlib.sha256()
    start = perf_counter()
    for _ in range(steps):
        before = counts["tree"]
        part = Partition(data.graph, dict(enumerate(map(int,labels))))
        proposal = recom(part,"population",data.ideal,P["epsilon"],P["node_repeats"],method=method)
        candidate = np.array([proposal.assignment[i] for i in range(len(labels))])
        check = perf_counter()
        ok = data.feasible(candidate,"baseline")
        times["feasibility"] += perf_counter()-check
        if not ok: raise ValueError("Invalid native proposal")
        labels = candidate
        assignments.update(labels.astype("<i4").tobytes())
        trees_per_move.append(counts["tree"]-before)
    total=perf_counter()-start
    times["other"]=total-sum(times.values())
    return dict(proposals=steps,wall_seconds=total,phase_seconds=times,calls=counts,
                trees_per_proposal=counts["tree"]/steps,draw_counts=trees_per_move,
                assignment_sha256=assignments.hexdigest(),nice=os.getpriority(os.PRIO_PROCESS,0))
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--steps",type=int,default=300)
    args=parser.parse_args()
    result=measure(args.steps)
    with args.output.open("x") as out: json.dump(result,out,indent=2)
