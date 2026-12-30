"""Execute a 1.0.4 constrained chain only with a common selection lock and eight qualified starts."""
import fcntl
import json
from pathlib import Path
from unittest.mock import patch
import sys
import numpy as np
from gerrychain.tree import random_spanning_tree

from compact_runtime import Compact
from protocol import P,HERE,digest,schedule
import campaign


def select(rows):
    states=set(P['selection_states'])
    weights=sorted(P['county_tree_weights'])
    n=P['chains']*(P['selection_steps']-P['burn_in'])
    cutoff=P['minimum_joint_fraction']*n
    by_weight={}
    for row in rows:
        weight=row['weight']
        group=by_weight.setdefault(weight,{})
        if weight not in weights or row['state'] in group or row['state'] not in states:
            raise ValueError('Unknown or duplicate selection cell')
        if row['retained']!=n or not 0<=row['both']<=n or len(row['chains'])!=P['chains'] or len(set(row['chains']))!=P['chains']:
            raise ValueError('Invalid selection cell evidence')
        group[row['state']]=row['both']
    for weight in weights:
        group=by_weight.get(weight,{})
        expected=set(P['prior_completed_selection_states'].get(str(weight),states))
        if set(group)!=expected:raise ValueError('Missing or unexpected state at tested weight')
        if min(group.values())>=cutoff:
            if set(group)!=states:raise ValueError('Incomplete weight cannot qualify')
            if any(w>weight for w in by_weight):raise ValueError('Trials beyond qualifying weight')
            return weight
    return None


def evidence(root,state,tier,data_root):
    lock=campaign.read(root/'selection.json')
    weight=select(lock['rows'])
    if weight is None or weight!=lock['weight']:raise ValueError('No qualifying common weight')
    seed_set=campaign.read(root/'start-set.json')
    if seed_set['state']!=state or seed_set['tier']!=tier or seed_set['weight']!=weight:
        raise ValueError('Start set mismatched')
    starts=seed_set['starts']
    if [s['chain'] for s in starts]!=list(range(P['chains'])):raise ValueError('Need distinct source chains')
    parent=data_root.parent
    inputs=parent/'rollout-dec06/state-capacity'/state/'bundle'
    base=campaign.read(parent/'rollout-dec06'/state/'enrollment-103.json')
    if not base['checks'] or any(v['status']!='pass' for v in base['checks'].values()):raise ValueError('Enrollment')
    data=Compact(inputs)
    ident=campaign.identity(HERE/'states'/f'{state}.json',data)
    if base['identity']['inputs']!=ident['inputs'] or base['identity']['config_sha256']!=ident['config_sha256']:
        raise ValueError('Input bundle differs from enrolled parent')
    if any(digest(data_root/state/n)!=h for n,h in ident['inputs'].items()):raise ValueError('Source pins changed')
    ident.update(selection_sha256=digest(root/'selection.json'),start_set_sha256=digest(root/'start-set.json'),
                 compact_manifest_sha256=digest(inputs/'manifest.json'),surcharge=weight)
    if any(s['bundle_sha256']!=ident['compact_manifest_sha256'] for s in starts):raise ValueError('Different start bundle')
    return data,ident,starts


def execute(data_root,runs,state,tier,end,chain=None,ready=None):
    root=runs/P['version']/state/tier
    data,ident,starts=evidence(root,state,tier,data_root)
    with (root/'gate.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        id_file=root/'identity.json'
        if id_file.exists() and campaign.read(id_file)!=ident:raise ValueError('Execution identity differs')
        if not id_file.exists():campaign.dump(id_file,ident)
    with (root/'wave.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH if chain is not None else fcntl.LOCK_EX)
        hist=campaign.history(root)
        if hist and campaign.decide(hist)[0] in ('frozen','stalled','did not converge'):return
        next_check=schedule()[len(hist)]
        if end>next_check or end%P['plan_interval'] or end<=0:raise ValueError('Invalid segment end')
        if chain is None:
            if end!=next_check:raise ValueError('Off schedule audit')
            return campaign.audit(root,data,ident,tier,end,hist)
        if chain not in range(P['chains']):raise ValueError('Invalid chain')
        def start(inputs,requested_tier,i):
            assert requested_tier==tier and i==chain
            labels=np.asarray(starts[i]['labels'],dtype=int)
            inputs.audit_assignment(labels)
            if not inputs.tier_feasible(labels,tier):raise ValueError('Infeasible start')
            return labels
        for node in data.graph:data.graph.nodes[node]['county']=data.counties[node]
        def tree(graph,region_surcharge=None):
            if region_surcharge:raise ValueError('Duplicate surcharge')
            return random_spanning_tree(graph,region_surcharge={'county':ident['surcharge']})
        def mark(phase,step):
            if ready and phase=='commit' and not ready.exists():ready.touch()
        with patch.object(campaign,'chain_start',start),patch.object(campaign,'SparseTree',return_value=tree):
            campaign.run_chain(root,data,ident,tier,chain,end,mark)


def cli(args):
    if args.action=='worker' and args.chain is None:raise ValueError('Missing chain ID')
    if sys.platform=='darwin' and args.action=='worker':
        from mac_sweep import priority
        priority()
    return execute(args.data,args.output,args.state,args.tier,args.end,args.chain if args.action=='worker' else None)


if __name__=='__main__':
    from mac_sweep import priority
    priority()
    state,tier,data,runs,chain,end,marker=sys.argv[1:]
    execute(Path(data),Path(runs),state,tier,int(end),int(chain),Path(marker))
