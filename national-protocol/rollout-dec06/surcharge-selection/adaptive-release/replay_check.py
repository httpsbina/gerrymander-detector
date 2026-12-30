"""Exercise the resumption contract in fresh interpreters on the current platform."""
import argparse
import json
import os
from pathlib import Path
import pickle
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

import networkx as nx
import numpy as np
import pandas as pd

from campaign import run_chain, seed, segments, identity
from protocol import HERE, Inputs, P, digest, metrics
from test_protocol import fixture


def load(folder):
    cfg=json.loads((folder/"ZZ.json").read_text())
    return Inputs(cfg,folder)


def worker(folder, arm, end):
    data=load(folder)
    ident=identity(folder/"ZZ.json",data)
    run_chain(folder/arm,data,ident,"baseline",0,end)


def verify(folder,arm):
    data=load(folder)
    ident=identity(folder/"ZZ.json",data)
    line={"run":ident,"tier":"baseline","chain":0,"seed":seed("ZZ","baseline",0)}
    labels=np.full(len(data.ids),-1)
    steps=0
    for part,_ in segments(folder/arm/"chain-0",200,line):
        frame=pd.read_csv(part/"trace.csv",float_precision="round_trip")
        deltas=(part/"deltas.jsonl").read_text().splitlines()
        if len(deltas)!=100 or len(frame)!=100: raise ValueError("Wrong segment length")
        for delta,row in zip(deltas,frame.to_dict("records")):
            steps+=1
            if row["step"]!=steps: raise ValueError("Nonconsecutive trace")
            for i,v in json.loads(delta).items():labels[int(i)]=v
            if (set(labels)!=set(range(data.k)) or not data.feasible(labels,"baseline")
                    or not all(nx.is_connected(data.graph.subgraph(np.flatnonzero(labels==d))) for d in range(data.k))):
                raise ValueError("Invalid reconstructed partition")
            expected=data.score_full(labels)
            np.testing.assert_allclose([row[m] for m in metrics()],[expected[m] for m in metrics()],rtol=1e-12,atol=1e-12)
        with (part/"state.pkl").open("rb") as f: terminal,rng=pickle.load(f)
        np.testing.assert_array_equal(labels,terminal)
        import random
        random.Random().setstate(rng)
    return ident


def run(output):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        cfg=fixture(root)
        (root/"ZZ.json").write_text(json.dumps(cfg))
        for name in ("whole","split"): (root/name).mkdir()
        env={**os.environ,"PYTHONHASHSEED":"0","OPENBLAS_NUM_THREADS":"1"}
        def child(arm,end):
            subprocess.run([sys.executable,"-B",__file__,"--worker",str(root),arm,str(end)],env=env,check=True)
        child("whole",200)
        child("split",100)
        first=root/"split/chain-0/00000100"
        pins={f.name:digest(f) for f in first.iterdir()}
        child("split",200)
        if pins!={f.name:digest(f) for f in first.iterdir()}: raise ValueError("Committed prefix changed")
        ident=verify(root,"split")
        verify(root,"whole")
        equal=all(digest(f)==digest(root/"whole"/f.relative_to(root/"split")) for f in
                  (root/"split/chain-0").glob("[0-9]*/*"))
        receipt={"platform":platform.platform(),"python":sys.version,"package_versions":ident["versions"],
                 "protocol":P["version"],"release_sha256":ident["release_sha256"],"fixture":"two-district synthetic grid",
                 "hash_seed":env["PYTHONHASHSEED"],"restart_at":100,"end":200,"unchanged_prefix":True,
                 "valid_continuation":True,"byte_identical_in_this_test":equal}
        with output.open("x") as f:json.dump(receipt,f,indent=2)


if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--worker":
        worker(Path(sys.argv[2]),sys.argv[3],int(sys.argv[4]))
    else:
        p=argparse.ArgumentParser(description=__doc__);p.add_argument("output",type=Path)
        run(p.parse_args().output)
