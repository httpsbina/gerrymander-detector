"""Identify historical start paths from the first committed assignments and start rule."""
import csv
import numpy as np
from campaign import read
from compact_runtime import Compact
from protocol import HERE,P,digest

def inventory():
    rows=[]
    for state in ('RI','NC','AL','TX'):
        bundle=HERE/'rollout-dec06/state-capacity'/state/'bundle'
        if not bundle.exists():continue
        data=Compact(bundle);refs=list(data.refs.items())
        for tier in P['tiers']:
            root=HERE/'pilot-runs'/P['version']/state/tier
            for first in sorted(root.glob('chain-*/00000100/receipt.json')):
                chain=int(first.parents[1].name.split('-')[1])
                receipt=read(first);deltas=first.with_name('deltas.jsonl')
                if digest(deltas)!=receipt['files']['deltas.jsonl']:raise ValueError('Invalid initial assignment')
                with deltas.open() as f:
                    import json
                    changes=json.loads(f.readline())
                labels=np.array([changes[str(i)] for i in range(len(data.ids))])
                name,ref=refs[chain%len(refs)]
                path='recursive_tree_part'
                if chain<P['reference_start_chains'] and np.array_equal(ref,labels):
                    path='reference '+name
                rows.append(dict(state=state,tier=tier,chain=chain,seed=receipt['identity']['seed'],
                           historical_path=path,evidence='reconstructed from sealed rule and first draw',
                           initial_receipt_sha256=digest(first)))
    return rows
if __name__=='__main__':
    rows=inventory();dest=HERE/'rollout-dec06/baseline-only/historical-starts.csv'
    with dest.open('w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
