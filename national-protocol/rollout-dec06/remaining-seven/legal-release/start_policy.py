"""Prospective pre-step-zero initialization for production worker interpreters."""
from contextlib import contextmanager
import hashlib
import json
import random
from pathlib import Path
from datetime import datetime,timezone

import networkx as nx
import numpy as np
from gerrychain import tree
import campaign
from protocol import P,digest
from pilot_queue import atomic_text

N_RETRIES=10
ORIGINAL=campaign.chain_start

def recipe(master):
    independent=random.Random(f'PEAK-start-retry-v1/{master}')
    return [master]+[independent.getrandbits(128) for _ in range(N_RETRIES+1)]

def reference(data,tier,chain):
    if chain>=P['reference_start_chains'] or 'compactness-roster.csv' in data.hashes:return None
    refs=list(data.refs.values())
    labels=refs[chain%len(refs)]
    if data.feasible(labels,tier) and all(nx.is_connected(data.graph.subgraph(np.flatnonzero(labels==d))) for d in range(data.k)):
        return labels
    return None

def expected_failure(exc):
    return (isinstance(exc,(tree.BalanceError,tree.PopulationBalanceError,tree.ReselectException)) or
            str(exc).startswith(('Could not find a possible cut','No feasible start within','Fallback partition failed',
                                 'Incomplete checkpoint assignment','Checkpoint exceeds population tolerance','Disconnected checkpoint district')))

def initialize(data,tier,chain,folder):
    master=campaign.seed(data.cfg['state'],tier,chain)
    seeds=recipe(master)
    path=folder/f'chain-{chain}'/'start-policy.json'
    record=dict(policy='start-retry-v1',implementation=digest(Path(__file__)),state=data.cfg['state'],tier=tier,
                chain=chain,master_seed=master,attempts=[])
    if path.exists():
        previous=json.loads(path.read_text())
        if previous.get('terminal_failure') and previous['implementation']==record['implementation']:
            raise RuntimeError('Previously logged fallback failure requires review')
        archived=path.parent/('start-attempts-'+digest(path)+'.json')
        if not archived.exists():atomic_text(archived,path.read_text())
    record['invoked_at']=datetime.now(timezone.utc).isoformat()
    src=folder/'start-policy-source'/record['implementation']/'start_policy.py'
    if not src.exists():atomic_text(src,Path(__file__).read_text())
    def write():atomic_text(path,json.dumps(record,indent=2)+'\n')
    for attempt,draw_seed in enumerate(seeds):
        ordinary=attempt<=N_RETRIES
        entry=dict(index=attempt,seed=draw_seed,path='recursive_tree_part' if ordinary else 'recursive_seed_part',status='started')
        record['attempts'].append(entry);write()
        random.seed(draw_seed)
        try:
            if ordinary:
                labels=reference(data,tier,chain)
                if labels is None:labels=ORIGINAL(data,tier,chain)
                else:entry['path']='reference'
            else:
                assignment=tree.recursive_seed_part(data.graph,list(range(data.k)),data.ideal,'population',P['epsilon'],node_repeats=P['node_repeats'])
                labels=np.array([assignment[i] for i in range(len(data.ids))])
                if not data.feasible(labels,tier):raise ValueError('Fallback partition failed the tier gate')
            data.audit_assignment(labels)
        except Exception as exc:
            entry.update(status='failed',error=f'{type(exc).__name__}: {exc}')
            if not ordinary:record['terminal_failure']=True
            write()
            if not ordinary or not expected_failure(exc):raise
            continue
        entry.update(status='accepted',assignment_sha256=hashlib.sha256(np.asarray(labels,dtype='<i8').tobytes()).hexdigest())
        record['actual_start_seed']=draw_seed;record['path']=entry['path'];write()
        return labels

@contextmanager
def installed(folder):
    # The pinned runner looks up this hook only for a chain with no committed
    # segments. Production workers are single-chain, single-thread interpreters.
    old=campaign.chain_start
    campaign.chain_start=lambda data,tier,chain:initialize(data,tier,chain,folder)
    try:yield
    finally:campaign.chain_start=old
