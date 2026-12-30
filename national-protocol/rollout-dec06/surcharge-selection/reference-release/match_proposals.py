"""Emit a hash per proposed assignment and a terminal RNG hash for paired comparison."""
import argparse
from functools import partial
import hashlib
import json
from pathlib import Path
import pickle
import random
from time import perf_counter
import numpy as np
from gerrychain import Partition
from gerrychain.proposals import recom
from gerrychain.tree import bipartition_tree
from campaign import chain_start, seed
from protocol import P
from time_texas import inputs
from tree_candidate import SparseTree

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",choices=["native","sparse"])
    parser.add_argument("output",type=Path)
    parser.add_argument("--steps",type=int,default=2000)
    args=parser.parse_args()
    data,_=inputs()
    random.seed(seed("TX","baseline",0))
    labels=chain_start(data,"baseline",0)
    method=bipartition_tree if args.engine=="native" else partial(bipartition_tree,spanning_tree_fn=SparseTree())
    hashes=[]
    start=perf_counter()
    for _ in range(args.steps):
        partition=Partition(data.graph,dict(enumerate(map(int,labels))))
        proposal=recom(partition,"population",data.ideal,P["epsilon"],P["node_repeats"],method=method)
        labels=np.fromiter((proposal.assignment[i] for i in range(len(labels))),dtype="<i4",count=len(labels))
        if not data.feasible(labels,"baseline"): raise ValueError("Unbalanced proposal")
        hashes.append(hashlib.sha256(labels.tobytes()).hexdigest())
    report=dict(engine=args.engine,proposals=args.steps,wall_seconds=perf_counter()-start,
                assignments=hashes,rng_sha256=hashlib.sha256(pickle.dumps(random.getstate())).hexdigest())
    with args.output.open("x") as f: json.dump(report,f)
