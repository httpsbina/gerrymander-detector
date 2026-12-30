"""Check retained surcharge draws and both proposed start sets on the revised unit floor."""
import csv
import json
from pathlib import Path

import numpy as np

def verify(state, requested_tier, data, bundle, trial, run, campaign):
    floors = trial.parent/'dec09-decisions/compactness-floors.csv'
    with floors.open() as stream:
        row, = [r for r in csv.DictReader(stream) if r['state']==state]
    floor = float(row['new'])
    if abs(data.pp_floor-floor)>1e-12:
        raise ValueError(f'{state} bundle does not use the revised floor')
    selection = campaign.read(trial/'tier-selection.json')
    weight = selection['weight']
    # Use certified trial segments on exactly the production geometry.
    source = trial/state/str(weight)
    pin = campaign.digest(bundle/'manifest.json')
    hits = retained = 0
    for chain in range(8):
        folder = source/f'chain-{chain}'
        identity = campaign.read(folder/'00000100/receipt.json')['identity']
        if (identity['chain']!=chain or identity['tier']!='baseline' or
                identity['run']['bundle']!=pin or identity['run']['state']!=state or
                identity['run']['weight']!=weight):
            raise ValueError('Trial identity differs from the production geometry or selection')
        step = 0
        for part, _ in campaign.segments(folder,3000,identity):
            with (part/'trace.csv').open() as stream:
                for draw in csv.DictReader(stream):
                    step += 1
                    if int(draw['step'])!=step:
                        raise ValueError('Missing or repeated trial draw')
                    if step>500:
                        score=float(draw['mean_polsby_popper'])
                        if not np.isfinite(score):
                            raise ValueError('Missing compactness score')
                        hits += score>=floor
                        retained += 1
        if step!=3000:
            raise ValueError('Incomplete trial')
    if retained!=20000 or (requested_tier=='compactness' and hits<1000):
        raise ValueError(f'Compactness feasibility at the selected weight: {hits}/{retained}')
    starts_checked = {}
    for tier in ('compactness','counties'):
        path=run/tier/'start-set.json'
        if tier!=requested_tier and not path.exists():
            continue
        starts = campaign.read(path)['starts']
        if len(starts)!=8 or {s['chain'] for s in starts}!=set(range(8)):
            raise ValueError(f'Incomplete {tier} starting plans')
        scores=[]
        for start in starts:
            labels=np.asarray(start['labels'])
            data.audit_assignment(labels)
            score=float(data.pp(labels))
            if not np.isfinite(score) or score<floor or not data.tier_feasible(labels,tier):
                raise ValueError(f'{tier} source chain {start["chain"]} fails the revised start check')
            scores.append(score)
        starts_checked[tier]=scores
    return dict(floor=floor,weight=weight,hits=hits,retained=retained,scores=starts_checked,
                start_sets={t:campaign.digest(run/t/'start-set.json') for t in starts_checked})
