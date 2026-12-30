"""Stream every retained assignment into pointwise seats-votes percentiles."""
import csv, json, argparse
from pathlib import Path
import numpy as np
from parity_panel import POSTER, ROOT, sha


def band(state, year, preview=False):
    evidence = ROOT/'enacted-results'/f'{state}-baseline-provenance.json'
    info = json.loads(evidence.read_text())
    (name, pin), = info['manifests'].items()
    path = ROOT/name
    assert sha(path) == pin
    if not preview:
        snap = json.loads((POSTER/'jan03-snapshot.json').read_text())
        row, = [r for r in snap['tiers'] if r['state']==state and r['tier']=='baseline']
        assert row['status']=='frozen' and row['receipts'][name]==pin
    m = json.loads(path.read_text())
    assert (m['state'], m['tier'], m['status']) == (state, 'baseline', 'frozen')
    folder = 'state-capacity' if state in ('NC','AL') else 'county-controls/mmap-bundles'
    b = ROOT/'rollout-dec06'/folder/state/'bundle'
    assert sha(b/'manifest.json') == info['bundle_sha256']
    meta = json.loads((b/'manifest.json').read_text())
    def load(key):
        assert sha(b/key)==meta['arrays'][key]
        return np.load(b/key, mmap_mode='r')
    k = meta['districts']
    race = f'pres{year}'
    votes = load(f"votes_{meta['elections'].index(race)}.npy")
    low, high = m['protocol']['swing_range_percent']
    pct = np.arange(low*10, high*10+1)/10
    grid = pct/100
    def thresholds(totals):
        d,r = totals.transpose(2,0,1)
        assert np.all(d+r>0)
        s = (d.sum(axis=1)/(d+r).sum(axis=1))[:,None]
        frac = (d+r)/(2*np.maximum(d,r))
        return np.sort(np.where(d>=r, s*frac, 1-(1-s)*frac), axis=1)
    def check(tips, totals, rows):
        for key, values in [('observed_seats',(totals[:,:,0]>totals[:,:,1]).sum(axis=1)),
                            ('parity_seats',(tips<.5).sum(axis=1)),
                            ('majority_threshold_pct',100*tips[:,k//2])]:
            expected = [float(x[race+'.'+key]) for x in rows]
            assert np.allclose(values,expected,atol=1e-9,rtol=0), key
    enacted = {}
    for j, ref in enumerate(meta['references']):
        plan = load(f'reference_{j}.npy')
        totals = np.array([[votes[plan==d].sum(axis=0) for d in range(k)]])
        tips = thresholds(totals)
        check(tips, totals, [info['unit_scores'][ref]])
        enacted[ref] = np.searchsorted(tips[0], grid, side='left').tolist()
    assert len(enacted)==2
    # At grid index g the jth seat is won iff its threshold is strictly below g.
    hist = np.zeros((k,len(grid)+1),dtype=np.int64)
    burn = m['protocol']['burn_in']
    for chain, head in enumerate(m['chain_heads']):
        parent = None
        plan = np.full(len(votes),-1,dtype=int)
        for end in range(100,m['steps']+1,100):
            p = path.parents[2]/f'chain-{chain}'/f'{end:08d}'/'receipt.json'
            rec = json.loads(p.read_text())
            assert rec['parent']==parent and rec['identity']['chain']==chain and rec['end']==end
            parent = sha(p)
            delta, trace = (p.with_name(f) for f in ('deltas.jsonl','trace.csv'))
            for f in (delta,trace):
                assert sha(f)==rec['files'][f.name]
            totals = np.empty((100,k,2))
            with delta.open() as stream:
                for i,line in zip(range(100),stream,strict=True):
                    changes = json.loads(line)
                    for unit,label in changes.items():
                        plan[int(unit)] = label
                    if i==0:
                        assert plan.min()==0 and plan.max()==k-1
                    if i and not changes:
                        totals[i] = totals[i-1]
                    else:
                        for col in range(2):
                            totals[i,:,col] = np.bincount(plan,weights=votes[:,col],minlength=k)
            with trace.open() as stream:
                rows = list(csv.DictReader(stream))
            assert [int(x['step']) for x in rows]==list(range(end-99,end+1))
            tips = thresholds(totals)
            check(tips, totals, rows)
            retained = tips[max(0,burn-end+100):]
            np.add.at(hist,(np.arange(k),np.searchsorted(grid,retained,side='right')),1)
        assert parent==head
    n = 8*(m['steps']-burn)
    assert np.all(hist.sum(axis=1)==n)
    survival = hist[:,:-1].cumsum(axis=1)
    assert np.all(np.diff(survival,axis=0)<=0)
    # Inverse empirical CDF at each grid point.
    bounds = {str(q): (100*(n-survival)<q*n).sum(axis=0).tolist() for q in (5,50,95)}
    return dict(state=state,year=year,n=n,percent=pct.tolist(),enacted=enacted,
                percentiles=bounds,manifest_sha256=pin,provenance_sha256=sha(evidence),
                script_sha256=sha(Path(__file__)))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('state')
    parser.add_argument('--race',default='2024',choices=['2020','2024'])
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    data=band(args.state,args.race,args.check)
    i=data['percent'].index(50)
    print(data['state'],data['year'],data['n'],{k:v[i] for k,v in data['percentiles'].items()})
    if not args.check:
        data['snapshot_sha256']=sha(POSTER/'jan03-snapshot.json')
        out=POSTER/'bands'
        out.mkdir(exist_ok=True)
        (out/f'{args.state}-{args.race}.json').write_text(json.dumps(data,indent=2)+'\n')
