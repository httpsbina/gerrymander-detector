"""Post-baseline 0.75 trials, isolated from production chain histories."""
import csv
from pathlib import Path
import json
from unittest.mock import patch

import numpy as np
from gerrychain.tree import random_spanning_tree

HERE = Path(__file__).resolve().parent
NATIONAL = HERE.parents[1]
TRIALS = HERE.parent/'state-feasibility'
PILOTS = {'RI','NC','AL','TX','PA'}
TIERS = ('compactness','counties')

from redraw_priority import enrolled_order

def dispatched(state):
    return any((NATIONAL/'pilot-runs').glob(f'*/{state}/baseline/chain-*/[0-9]*/receipt.json'))

def next_job(busy,failed):
    for state in enrolled_order():
        if state in PILOTS or (state,'feasibility') in failed:
            continue
        root=TRIALS/state
        if (root/'result.json').exists() or not (HERE/'mmap-bundles'/state/'baseline-verified.json').is_file() or not dispatched(state):
            continue
        missing=[i for i in range(8) if not (root/f'chain-{i}'/'qualifying.json').exists()]
        for i in missing or [None]:
            job=(state,'feasibility',i,3000)
            if job not in busy:
                return job

def classify(hits, starts):
    if hits < 1000:
        return 'infeasible'
    return 'qualified' if len(starts)==8 else 'qualifies; missing distinct-chain starts'

def run(state, chain, data, proof, bundle, campaign, installed, save):
    root=TRIALS/state
    root.mkdir(parents=True,exist_ok=True)
    weight=0.75
    if state not in enrolled_order() or not dispatched(state):
        raise ValueError('A dispatched, enrolled baseline is required')
    pin=campaign.digest(bundle/'manifest.json')
    if proof['manifest']!=pin or data.hashes!=proof['identity']['inputs']:
        raise ValueError('Trial inputs differ from the verified baseline')
    identity=dict(scope='post-baseline feasibility',state=state,weight=weight,bundle=pin,
                  release=proof['release_sha256'],runner=campaign.digest(Path(__file__)))
    floor=data.pp_floor
    if state in ('IL','CT'):
        with (HERE.parent/'dec09-decisions/compactness-floors.csv').open() as f:
            required=next(float(r['new']) for r in csv.DictReader(f) if r['state']==state)
        if abs(floor-required)>1e-12:
            raise ValueError('Revised enacted compactness floor required')
    if chain is None:
        records=[campaign.read(root/f'chain-{i}/qualifying.json') for i in range(8)]
        for i,r in enumerate(records):
            if (r['identity']!=identity or r['chain']!=i or r['retained']!=2500 or
                    r['head']!=campaign.digest(root/f'chain-{i}/00003000/receipt.json')):
                raise ValueError('Invalid trial summary or changed checkpoint')
        result=dict(identity=identity,retained=20000,floor=floor,cap=int(data.split_cap),tiers={})
        for tier in TIERS:
            hits=sum(r['hits'][tier] for r in records)
            starts=[r['starts'][tier] for r in records if tier in r['starts']]
            status=classify(hits,starts)
            result['tiers'][tier]=dict(hits=hits,share=hits/20000,status=status,
                                       source_chains=[s['chain'] for s in starts])
            if status=='qualified':
                save(root/(tier+'-starts.json'),dict(state=state,tier=tier,weight=weight,starts=starts))
        save(root/'decisions.json',result)
        release_tiers(state,result,data,proof,campaign,save)
        save(root/'result.json',result)
        return
    def tree(graph,region_surcharge=None):
        if region_surcharge:raise ValueError('Duplicate surcharge')
        return random_spanning_tree(graph,region_surcharge={'county':weight})
    for node in data.graph:
        data.graph.nodes[node]['county']=data.counties[node]
    with installed(root),patch.object(campaign,'SparseTree',return_value=tree):
        campaign.run_chain(root,data,identity,'baseline',chain,3000)
    lineage=dict(run=identity,tier='baseline',chain=chain,seed=campaign.seed(state,'baseline',chain))
    labels=np.full(len(data.ids),-1)
    hits=dict.fromkeys(TIERS,0)
    starts={}
    step=0
    for part,head in campaign.segments(root/f'chain-{chain}',3000,lineage):
        with (part/'trace.csv').open() as f,(part/'deltas.jsonl').open() as g:
            for row,delta in zip(csv.DictReader(f),g,strict=True):
                step+=1
                if int(row['step'])!=step:raise ValueError('Missing or repeated trial draw')
                for k,v in json.loads(delta).items():labels[int(k)]=v
                if step<=500:continue
                pp=float(row['mean_polsby_popper'])
                if abs(pp-floor)<=1e-12:pp=data.pp(labels)
                passed=dict(compactness=pp>=floor,counties=data.splits(labels)<=data.split_cap)
                for tier in TIERS:
                    if not passed[tier]:continue
                    hits[tier]+=1
                    if tier in starts or (state in ('IL','CT') and pp<floor):continue
                    data.audit_assignment(labels)
                    if not data.tier_feasible(labels,tier):raise ValueError('Invalid qualifying draw')
                    starts[tier]=dict(chain=chain,step=step,receipt=head,labels=labels.tolist(),bundle_sha256=pin)
    if step!=3000:raise ValueError('Incomplete trial')
    save(root/f'chain-{chain}/qualifying.json',dict(chain=chain,identity=identity,head=head,retained=2500,hits=hits,starts=starts))

def release_tiers(state,result,data,proof,campaign,save):
    """Expose worker receipts only after all eligible source plans are verified."""
    import fcntl
    import io
    from pilot_queue import atomic_text
    work=TRIALS/state
    base=NATIONAL/'pilot-runs/1.0.4'/state
    checked={}
    def publish(path,value):
        if path.exists() and campaign.read(path)!=value:
            raise ValueError(f'Existing lineage differs at {path}')
        save(path,value)
    selection=campaign.read(HERE.parent/'surcharge-selection/tier-selection.json')
    if selection['weight']!=result['identity']['weight']:
        raise ValueError('Common surcharge lock differs')
    for tier,summary in result['tiers'].items():
        if summary['status']!='qualified':continue
        source=campaign.read(work/(tier+'-starts.json'))
        if [r['chain'] for r in source['starts']]!=list(range(8)):
            raise ValueError('Distinct source chains required')
        for start in source['starts']:
            labels=np.asarray(start['labels'])
            data.audit_assignment(labels)
            if not data.tier_feasible(labels,tier) or (state in ('IL','CT') and data.pp(labels)<result['floor']):
                raise ValueError('Source plan fails the state threshold')
        root=base/tier
        root.mkdir(parents=True,exist_ok=True)
        publish(root/'selection.json',selection)
        publish(root/'start-set.json',source)
        checked[tier]=campaign.digest(root/'start-set.json')
    for tier,pin in checked.items():
        root=base/tier
        identity=dict(proof['identity'],selection_sha256=campaign.digest(root/'selection.json'),
                      start_set_sha256=pin,compact_manifest_sha256=proof['manifest'],surcharge=selection['weight'],
                      feasibility_sha256=campaign.digest(work/'decisions.json'))
        worker=dict(proof,tier=tier,identity=identity,revised_floor=dict(start_sets=checked))
        publish(HERE/'mmap-bundles'/state/(tier+'-verified.json'),worker)
    with (NATIONAL/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        table=NATIONAL/'status.csv'
        with table.open() as f:
            rd=csv.DictReader(f);fields=rd.fieldnames;rows=list(rd)
        for row in rows:
            if row['state']==state and row['tier'] in TIERS:
                summary=result['tiers'][row['tier']]
                row['protocol']='1.0.4'
                if 'feasibility_075' in fields:
                    row['feasibility_075']=f"{summary['hits']}/20000"
                row['status']=f"{summary['status']} at surcharge 0.75 ({summary['hits']}/20000)"
        buf=io.StringIO();writer=csv.DictWriter(buf,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        atomic_text(table,buf.getvalue())
        handoff=NATIONAL.parent/'HANDOFF.md'
        marker=f'<!-- feasibility {state} {campaign.digest(work/"decisions.json")} -->'
        if marker not in handoff.read_text():
            with handoff.open('a') as f:
                f.write(f'\n{marker}\n\n{state} surcharge 0.75: '+', '.join(
                    f"{t} {s['hits']}/20,000 ({s['status']})" for t,s in result['tiers'].items())+'.\n')
