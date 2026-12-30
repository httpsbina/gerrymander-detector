"""Inclusive continuous-gain comparisons on original and refined saved Texas plans."""
import json
import pickle
from collections import defaultdict
from pathlib import Path
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.sparse import csr_matrix

from ensemble import continuous_scan
from historical import count_window, WIDTHS, log_odds_tips, proportional_tips, rational_tips
from inputs import HERE, PROJECT, ROOT, STATES, blocks, checked, sha, sources
from scan import CAMPAIGN, GRID
from robustness import margin, statewide_share

refined = PROJECT/'refined-ensemble-20261125'
sys.path.insert(0,str(refined))
from run import pinned, COHORTS

out = HERE/'texas-ensemble-widths'
out.mkdir(exist_ok=True)
manifest, archived, hashes, models = sources('tx')
frame, votes = blocks('tx',hashes,models)
cfg = STATES['tx']
contest_names = [m['office'] for m in models]

def table(folder,name):
    pins=json.loads((folder/'provenance.json').read_text())['output_sha256']
    return pd.read_csv(checked(folder/name,pins[name]))

enacted = table(HERE/'historical','map_summary.csv').query("state=='tx' and map=='PLANC2333'").set_index(['swing','contest','width_pp'])
arch_scores = {s:table(HERE/s,'reference_draws.csv').query("state=='tx'").set_index(['seed','step','contest']).sort_index() for s in ('log_odds','proportional')}

# Check that every early saved assignment belongs to the independently registered 70k freeze.
old = json.loads((ROOT/'deliverables/texas-baseline-freeze-70000/freeze_manifest.json').read_text())
early = []
for name,h in old['checksums'].items():
    if '/ensembles/' in name and name.endswith('.csv'):
        trace=pd.read_csv(checked(ROOT/name,h),usecols=['seed','step','plan_hash'])
        early.append(trace.loc[(trace.step>=599)&(trace.step%100==99)])
early=pd.concat(early).sort_values(['seed','step']).reset_index(drop=True)
keys=['seed','step','plan_hash']
assert early.equals(archived.loc[archived.step<70000,keys].sort_values(keys[:2]).reset_index(drop=True))

def projections(codes,n):
    columns=[]
    for i in range(len(models)):
        d,r=votes[:,i,:].T
        t=(d+r).astype(float)
        with np.errstate(divide='ignore',invalid='ignore'):
            odds=np.where(t>0,np.log(d)-np.log(r),0.)
        for target in GRID:
            shift=brentq(lambda x: statewide_share(odds,t,x)-target/100,-40,40,xtol=1e-14)
            columns.append(np.bincount(codes,weights=margin(odds,t,shift),minlength=n))
    return np.ascontiguousarray(np.array(columns).T)

def scoring(labels,codes,projected,contest_index):
    matrix=csr_matrix((np.ones(len(labels)),(labels-1,np.arange(len(labels)))),shape=(38,len(labels)))
    margins=matrix @ projected[:,contest_index*len(GRID):(contest_index+1)*len(GRID)]
    if np.min(abs(margins))<1e-7:
        return None
    return (margins>0).sum(axis=0)

def log_hits(curve,labels,codes,i):
    tips=None
    hits=[]
    for width in WIDTHS:
        threshold=enacted.at[('log_odds',contest_names[i],width),'continuous_gain']
        lag=int(2*width)
        if curve is not None:
            lower=max(curve[lag:]-curve[:-lag])
            upper=max(curve[lag+1:]-curve[:-lag-1])
            if lower>=threshold or upper<threshold:
                hits.append(lower>=threshold)
                continue
        if tips is None:
            tips=np.sort(100*np.array(log_odds_tips(*votes[:,i,:].T,labels[codes],38)))
        def passes(eps):
            first, last=tips[:len(tips)-threshold+1],tips[threshold-1:]
            return bool(np.any((first>=40+eps)&(last<60-eps)&(last-first<width-2*eps)))
        assert passes(1e-8)==passes(-1e-8)
        hits.append(passes(1e-8))
    return hits

rows=[]
def save(label,cohort,seed,step,plan,swing,i,hits):
    rows.append((label,cohort,seed,step,plan,swing,contest_names[i],*map(int,hits)))

def frozen_original():
    for cohort, group in cfg['groups'].items():
        spec=manifest['experiments'][group]
        units=gpd.read_file(checked(ROOT/spec['dataset'],hashes[spec['dataset']]),layer='precincts',columns=['UNIQUE_ID'],ignore_geometry=True)
        codes=pd.Index(units.UNIQUE_ID).get_indexer(frame.UNIT)
        assert min(codes)>=0
        projected=projections(codes,len(units))
        transition,=spec['platform_transitions']
        record=json.loads(checked(ROOT/transition['path'],transition['sha256']).read_text())
        switches={r['seed']:r['first_new_segment_step'] for r in record['chains']}
        tag=f"{spec['epsilon']:g}".replace('.','p')
        for row in archived.loc[archived[cfg['cohort']]==cohort].itertuples():
            labels=None
            for i,name in enumerate(contest_names):
                prop=arch_scores['proportional'].loc[(row.seed,row.step,name)]
                log=arch_scores['log_odds'].loc[(row.seed,row.step,name)]
                assert row.plan_hash==prop.plan_hash==log.plan_hash
                gains=[prop['continuous_maximum_'+f'{w:g}'.replace('.','_')] for w in WIDTHS]
                save('original',cohort,row.seed,row.step,row.plan_hash,'proportional',i,[g>=enacted.at[('proportional',name,w),'continuous_gain'] for g,w in zip(gains,WIDTHS)])
                grid=[log.grid_maximum_1,log.grid_maximum_1_5,log.grid_maximum_2]
                # A 2.5-point grid window decomposes into a 1- and a 1.5-point window.
                upper=[grid[1],grid[2],grid[0]+grid[1]]
                thresholds=[enacted.at[('log_odds',name,w),'continuous_gain'] for w in WIDTHS]
                if all(lo>=t or hi<t for lo,hi,t in zip(grid,upper,thresholds)):
                    hits=[lo>=t for lo,t in zip(grid,thresholds)]
                else:
                    if labels is None:
                        end=row.step+1
                        base=CAMPAIGN/'source_histories'/group if end<switches[row.seed] else CAMPAIGN/'verification'/group/'native_boundary'
                        path=base/'checkpoints'/f"{spec['prefix']}_checkpoint_eps{tag}_seed{row.seed}_next{end}.pkl"
                        with checked(ROOT/path,hashes[str(path)]).open('rb') as f:cp=pickle.load(f)
                        assert (cp['seed'],cp['next_step'],cp['plan_hash'])==(row.seed,end,row.plan_hash)
                        labels=np.fromiter((cp['assignment'][n] for n in range(len(units))),int)
                    hits=log_hits(scoring(labels,codes,projected,i),labels,codes,i)
                save('original',cohort,row.seed,row.step,row.plan_hash,'log_odds',i,hits)
        print('finished',cohort,flush=True)

def refined_draws():
    pin=pinned()
    units=gpd.read_file(pin['candidate_path'],layer='precincts',ignore_geometry=True)
    source=HERE/'block_parts/block_part_assignments.csv'
    parts=table(HERE/'block_parts',source.name)
    parts.GEOID20=parts.GEOID20.astype(str)
    codes=parts.set_index('GEOID20',verify_integrity=True).polygon_part.loc[frame.GEOID20].to_numpy()
    assert list(units.UNIQUE_ID)==[f'part-{n:05d}' for n in range(len(units))]
    projected=projections(codes,len(units))
    raw=np.column_stack([np.bincount(codes,weights=column) for column in votes.reshape(len(votes),-1).T])
    np.testing.assert_array_equal(raw,units[[f for m in models for f in m['columns']]])
    for policy,end in [('baseline',75000),('compactness',115000)]:
        receipt=json.loads((refined/f'{policy}_ranks_{end}/provenance.json').read_text())
        checked(refined/'campaign/diagnostics'/policy/f'{end:08d}.json',receipt['diagnostic_sha256'])
        for group,(_,seeds) in COHORTS.items():
            for seed in seeds:
                folder=refined/'campaign'/policy/group/str(seed)
                last=0
                parent=None
                seen=[]
                for seg in sorted(folder.glob('segment-*')):
                    rec=json.loads((seg/'segment.json').read_text())
                    assert rec['start']==last and rec['parent_checkpoint_sha256']==parent
                    trace=pd.read_csv(checked(seg/rec['trace'],rec['trace_sha256']),usecols=['step','plan_hash']).set_index('step')
                    for key,h in rec['checkpoint_sha256'].items():
                        with checked(seg/key,h).open('rb') as f:cp=pickle.load(f)
                        step=cp['next_step']-1
                        if step<500:continue
                        assert cp['plan_hash']==trace.at[step,'plan_hash']
                        seen.append(step)
                        labels=np.fromiter((cp['assignment'][n] for n in range(len(units))),int)
                        for i,name in enumerate(contest_names):
                            d,r=[np.bincount(labels,weights=w)[1:].astype(np.int64) for w in raw[:,2*i:2*i+2].T]
                            tips=np.sort(proportional_tips(d,r,d.sum(),r.sum())*100)
                            hits=[]
                            for w in WIDTHS:
                                k=int(enacted.at[('proportional',name,w),'continuous_gain'])
                                first,last_tip=tips[:len(tips)-k+1],tips[k-1:]
                                def fits(epsilon):
                                    return np.any((first>=40+epsilon)&(last_tip<60-epsilon)&(last_tip-first<w-2*epsilon))
                                hit=fits(1e-10)
                                if hit!=fits(-1e-10):
                                    hit=count_window(rational_tips(d,r,d.sum(),r.sum()),w)[0]>=k
                                hits.append(hit)
                            save(policy,group,seed,step,cp['plan_hash'],'proportional',i,hits)
                            save(policy,group,seed,step,cp['plan_hash'],'log_odds',i,log_hits(scoring(labels,codes,projected,i),labels,codes,i))
                    last,parent=rec['end'],rec['terminal_sha256']
                    if last==end:break
                assert sorted(seen)==list(range(599,end,100))
                print('finished',policy,seed,flush=True)

if __name__=='__main__':
    for job in sys.argv[1:] or ['original','refined']:
        rows.clear()
        (frozen_original if job=='original' else refined_draws)()
        df=pd.DataFrame(rows,columns=['ensemble','cohort','seed','step','plan_hash','swing','contest','1.0','1.5','2.0'])
        df.to_csv(out/f'{job}-hits.csv.gz',index=False,compression={'method':'gzip','mtime':0})
