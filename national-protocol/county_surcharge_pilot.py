"""Prospective county-weight sensitivity on the 1.0.3 baseline, outside production."""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gerrychain.tree import random_spanning_tree
import campaign
from compact_dispatch import verified
from mac_sweep import host_sample, priority
from pilot_queue import atomic_text
from protocol import HERE, P, digest
from start_policy import installed
from state_capacity import OUT, host_slot

ROOT = HERE / 'rollout-dec06' / 'county-surcharge-104'
STATES = ('NC', 'AL')
WEIGHTS = (0.25, 0.75)
END = 3000


def folder(state, weight):
    return ROOT / state / str(weight)


def worker(state, weight, chain, marker):
    priority()
    data, production, _ = verified(state)
    root = folder(state, weight)
    for node in data.graph:
        data.graph.nodes[node]['county'] = data.counties[node]
    # Give only the tree builder a surcharge. District-pair and balanced-cut
    # selection remain the 1.0.3 baseline, and both tier tests are post hoc.
    def tree(graph, region_surcharge=None):
        if region_surcharge:
            raise ValueError('Unexpected second surcharge')
        return random_spanning_tree(graph, region_surcharge={'county': weight})

    ident = dict(production=production, study='county-tree-sensitivity', weight=weight,
                 bundle=digest(OUT/state/'bundle/manifest.json'), runner=digest(Path(__file__)))
    def mark(phase, step):
        if phase == 'commit' and not marker.exists():
            marker.touch()
    with installed(root), patch.object(campaign, 'SparseTree', return_value=tree):
        campaign.run_chain(root, data, ident, 'baseline', chain, END, mark)
    # Count both marginal criteria on identical retained draws. Reconstruct
    # labels from the signed deltas and verify the checkpoint chain.
    import numpy as np
    import pickle
    labels = np.full(len(data.ids), -1)
    occupied = data.pop > 0
    _, county = np.unique(data.counties[occupied], return_inverse=True)
    n_counties = county.max() + 1
    total = compact = splits = both = 0
    lineage = dict(run=ident, tier='baseline', chain=chain, seed=campaign.seed(state,'baseline',chain))
    for segment, head in campaign.segments(root/f'chain-{chain}', END, lineage):
        with (segment/'trace.csv').open() as t, (segment/'deltas.jsonl').open() as d:
            for row, delta in zip(csv.DictReader(t), d, strict=True):
                for key, val in json.loads(delta).items():
                    labels[int(key)] = val
                if int(row['step']) <= P['burn_in']:
                    continue
                pp = float(row['mean_polsby_popper'])
                if abs(pp - data.pp_floor) <= 1e-12:
                    pp = data.pp(labels)
                counts = np.bincount(county * data.k + labels[occupied], minlength=n_counties*data.k)
                split_count = ((counts.reshape(-1,data.k)>0).sum(axis=1)>1).sum()
                a, b = pp >= data.pp_floor, bool(split_count <= data.split_cap)
                total += 1
                compact += a
                splits += b
                both += a and b
        with (segment/'state.pkl').open('rb') as f:
            np.testing.assert_array_equal(labels, pickle.load(f)[0])
    assert total == END - P['burn_in']
    result = dict(state=state,weight=weight,chain=chain,steps=END,retained=total,
                  pp_floor=data.pp_floor,split_cap=data.split_cap,compact=compact,
                  county=splits,both=both,head=head)
    atomic_text(root/f'chain-{chain}'/'shares.json', json.dumps(result, indent=2))


def main():
    priority()
    ROOT.mkdir(exist_ok=True)
    with host_slot(), TemporaryDirectory() as tmp:
        for state in STATES:
            selection = campaign.read(OUT/state/'compact/selection.json')
            limit = min(P['chains'],selection['workers'])
            if limit < 1:
                raise ValueError('No qualifying worker count')
            for weight in WEIGHTS:
                root = folder(state,weight)
                root.mkdir(parents=True,exist_ok=True)
                todo = list(range(P['chains']))
                active = {}
                warming = None
                _, swap = host_sample()
                try:
                    while active or todo:
                        time.sleep(1)
                        level, new_swap = host_sample()
                        can_add = level == 1 and new_swap <= swap
                        swap = new_swap
                        if shutil.disk_usage(root).free < 100_000_000_000:
                            raise OSError('Disk reserve')
                        for proc in list(active):
                            if proc.poll() is not None:
                                chain, _ = active.pop(proc)
                                if proc.returncode:
                                    raise RuntimeError(f'{state} {weight} chain {chain} failed')
                                if warming == proc:
                                    warming = None
                        if level != 1 and active:
                            proc = next(reversed(active))
                            chain, marker = active.pop(proc)
                            proc.terminate()
                            proc.wait()
                            marker.unlink(missing_ok=True)
                            todo.insert(0,chain)
                            if warming == proc:
                                warming = None
                        elif can_add and todo and len(active)<limit:
                            if warming and not active[warming][1].exists():
                                continue
                            chain = todo.pop(0)
                            marker = Path(tmp)/f'{state}-{weight}-{chain}'
                            with (root/f'worker-{chain}.log').open('a') as log:
                                proc = subprocess.Popen([sys.executable,__file__,state,str(weight),str(chain),str(marker)],
                                                        stdout=log,stderr=subprocess.STDOUT)
                            active[proc] = (chain,marker)
                            warming = proc
                finally:
                    for proc in active:
                        if proc.poll() is None:
                            proc.terminate()
                    for proc in active:
                        proc.wait()
                print(state, weight, 'complete', flush=True)
    rows = [campaign.read(folder(s,w)/f'chain-{i}'/'shares.json')
            for s in STATES for w in WEIGHTS for i in range(P['chains'])]
    with (ROOT/'shares.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        main()
    else:
        s, w, i, marker = sys.argv[1:]
        worker(s,float(w),int(i),Path(marker))
