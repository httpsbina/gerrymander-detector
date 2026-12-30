"""Monte Carlo precision of the two frozen NC presidential parity indicators."""
import csv
import arviz as az
import numpy as np
import pandas as pd
from campaign import read, seed, segments
from protocol import HERE, P, digest

legacy = HERE.parent / 'paired-paper-freeze-20261201/results'
paired = legacy / 'nc/paired_1.csv'
assert digest(paired) == read(legacy/'manifest.json')['output_sha256']['nc/paired_1.csv']
old = pd.read_csv(paired).sort_values(['seed', 'step'])
assert not old.duplicated(['seed','step']).any()
samples = {'legacy': {str(int(k)): g.parity_seats.to_numpy() for k,g in old.groupby('seed')}}
root = HERE/'pilot-runs/1.0.3/NC/baseline'
decision = read(root/'audits/00051800/decision.json')
assert decision['status']=='frozen' and decision['steps']==51800
samples['1.0.3'] = {}
for chain, expected in enumerate(decision['chain_heads']):
    draws = []
    ident = dict(chain=chain, run=read(root/'identity.json'), tier='baseline', seed=seed('NC','baseline',chain))
    for part, head in segments(root/f'chain-{chain}', decision['steps'], ident):
        with (part/'trace.csv').open() as f:
            draws.extend(int(r['pres2024.parity_seats']) for r in csv.DictReader(f) if int(r['step'])>P['burn_in'])
    assert head == expected and len(draws)==51300
    samples['1.0.3'][str(chain)] = draws
out = HERE/'rollout-dec06/NC'
rows, details = [], []
for method, chains in samples.items():
    for cutoff in (4,3):
        indicator = (np.array(list(chains.values()))<=cutoff).astype(float)
        share = indicator.mean()
        ess = float(az.ess(indicator, method='mean'))
        rates = indicator.mean(axis=1)*100
        rows.append(dict(method=method, cutoff=cutoff, chains=len(chains), hits=int(indicator.sum()),
                         draws=indicator.size, share_pct=100*share, indicator_ess=ess,
                         mcse_pp=100*np.sqrt(share*(1-share)/ess), min_pct=min(rates), max_pct=max(rates)))
        for chain, hits in zip(chains, indicator):
            details.append(dict(method=method, cutoff=cutoff, chain=chain, draws=len(hits), hits=int(hits.sum())))
assert [r['hits'] for r in rows]==[116,4,18377,229]
pd.DataFrame(rows).to_csv(out/'parity-tail-precision.csv', index=False)
pd.DataFrame(details).to_csv(out/'parity-tail-per-chain.csv', index=False)
