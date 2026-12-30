"""Replay continuous maximum gains and estimate grouped tail ESS."""
import ctypes
import tempfile
import subprocess
from fractions import Fraction
import arviz as az
from tx_ensemble_widths import (
    np,pd,json,pickle,sys,Path,HERE,ROOT,CAMPAIGN,cfg,manifest,hashes,archived,arch_scores,
    contest_names,models,frame,votes,gpd,checked,refined,COHORTS,pinned,table,WIDTHS,out,
    proportional_tips,rational_tips,count_window,log_odds_tips,
)

# With m=(D-R)/(D+R) and x=tanh(shift/2), the shifted margin is (m+x)/(1+m*x).
# The series after order K has error <= A*r^(K+1)/(1-r), |x|<=r,
# A=sum(turnout*(1-m*m)). The true derivative is >= A/(1+r)^2.
RADIUS=.55
ORDER=52
tmp=tempfile.TemporaryDirectory()
libpath=Path(tmp.name)/'gain_roots.dylib'
subprocess.run(['c++','-O3','-shared','-fPIC',str(HERE/'gain_roots.cpp'),'-o',str(libpath)],check=True)
solve=ctypes.CDLL(str(libpath)).root_shifts
arr=np.ctypeslib.ndpointer
solve.argtypes=[arr(dtype=np.int32,flags='C_CONTIGUOUS'),arr(dtype=np.float64,flags='C_CONTIGUOUS'),ctypes.c_int,ctypes.c_int,ctypes.c_double,arr(dtype=np.float64,flags='C_CONTIGUOUS')]
solve.restype=None

def coefficients(codes,i):
    d,r=votes[:,i,:].T
    t=d+r
    m=np.divide(d-r,t,out=np.zeros(len(d)),where=t>0)
    cols=[np.bincount(codes,weights=d-r)]
    term=t*(1-m*m)
    for k in range(ORDER):
        cols.append(np.bincount(codes,weights=term))
        term=term*(-m)
    units=np.ascontiguousarray(np.array(cols).T)
    state=units.sum(axis=0)/t.sum()
    shares=(1+np.polynomial.polynomial.polyval([-RADIUS,RADIUS],state))/2
    assert shares[0]<.39 and shares[1]>.61
    return units,state

def maxima(tips,error,exact):
    tips=np.sort(tips)
    def scan(eps):
        use=tips[(tips>=40+eps)&(tips<60-eps)]
        return [int(np.max(np.searchsorted(use,use+w-2*eps,side='left')-np.arange(len(use)),initial=0)) for w in WIDTHS]
    lo=scan(error)
    if lo!=scan(-error):
        return [count_window(exact(),w)[0] for w in WIDTHS]
    return lo

def collect(mode):
    rows=[]
    def score(seed,step,cohort,policy,cp,codes,coeff,raw):
        labels=np.fromiter((cp['assignment'][i] for i in range(len(cp['assignment']))),np.int32)
        assert len(labels)==len(coeff[0][0]) and labels.min()==1 and labels.max()==38
        for i,name in enumerate(contest_names):
            units,state=coeff[i]
            roots=np.empty(38)
            solve(labels,units,len(units),ORDER,RADIUS,roots)
            tips=50*(1+np.polynomial.polynomial.polyval(roots,state))
            # 1e-7 percentage points covers truncation, bisection and roundoff.
            exact=lambda:log_odds_tips(*votes[:,i,:].T,labels[codes],38)
            gain=maxima(tips,1e-7,exact)
            if step==599:
                truth=exact()
                assert gain==[count_window(truth,w)[0] for w in WIDTHS]
            rows.append((policy,cohort,seed,step,cp['plan_hash'],'log_odds',name,*gain))
            if mode=='original':
                old=arch_scores['proportional'].loc[(seed,step,name)]
                assert old.plan_hash==cp['plan_hash']
                gain=[int(old['continuous_maximum_'+f'{w:g}'.replace('.','_')]) for w in WIDTHS]
            else:
                d,r=[np.bincount(labels,weights=v)[1:].astype(np.int64) for v in raw[:,2*i:2*i+2].T]
                gain=maxima(100*proportional_tips(d,r,d.sum(),r.sum()),1e-10,lambda:rational_tips(d,r,d.sum(),r.sum()))
            rows.append((policy,cohort,seed,step,cp['plan_hash'],'proportional',name,*gain))
    if mode=='original':
        for cohort,group in cfg['groups'].items():
            spec=manifest['experiments'][group]
            units=gpd.read_file(checked(ROOT/spec['dataset'],hashes[spec['dataset']]),layer='precincts',columns=['UNIQUE_ID'],ignore_geometry=True)
            codes=pd.Index(units.UNIQUE_ID).get_indexer(frame.UNIT)
            assert min(codes)>=0
            coeff=[coefficients(codes,i) for i in range(2)]
            tr,=spec['platform_transitions']
            sw={r['seed']:r['first_new_segment_step'] for r in json.loads(checked(ROOT/tr['path'],tr['sha256']).read_text())['chains']}
            tag=f"{spec['epsilon']:g}".replace('.','p')
            for row in archived.loc[archived[cfg['cohort']]==cohort].itertuples():
                end=row.step+1
                base=CAMPAIGN/'source_histories'/group if end<sw[row.seed] else CAMPAIGN/'verification'/group/'native_boundary'
                path=base/'checkpoints'/f"{spec['prefix']}_checkpoint_eps{tag}_seed{row.seed}_next{end}.pkl"
                with checked(ROOT/path,hashes[str(path)]).open('rb') as f:cp=pickle.load(f)
                assert (cp['seed'],cp['next_step'],cp['plan_hash'])==(row.seed,end,row.plan_hash)
                score(row.seed,row.step,cohort,'original',cp,codes,coeff,None)
    else:
        units=gpd.read_file(pinned()['candidate_path'],layer='precincts',ignore_geometry=True)
        parts=table(HERE/'block_parts','block_part_assignments.csv')
        parts.GEOID20=parts.GEOID20.astype(str)
        codes=parts.set_index('GEOID20',verify_integrity=True).polygon_part.loc[frame.GEOID20].to_numpy()
        assert list(units.UNIQUE_ID)==[f'part-{n:05d}' for n in range(len(units))]
        raw=units[[f for m in models for f in m['columns']]].to_numpy()
        coeff=[coefficients(codes,i) for i in range(2)]
        for policy,end in [('baseline',75000),('compactness',115000)]:
            for group,(_,seeds) in COHORTS.items():
                for seed in seeds:
                    for seg in sorted((refined/'campaign'/policy/group/str(seed)).glob('segment-*')):
                        rec=json.loads((seg/'segment.json').read_text())
                        if rec['end']>end:break
                        for key,h in rec['checkpoint_sha256'].items():
                            with checked(seg/key,h).open('rb') as f:cp=pickle.load(f)
                            step=cp['next_step']-1
                            if step>=500:score(seed,step,group,policy,cp,codes,coeff,raw)
    keys=['ensemble','cohort','seed','step','plan_hash','swing','contest']
    widths=list(map(str,WIDTHS))
    result=pd.DataFrame(rows,columns=keys+widths).set_index(keys).sort_index()
    hits=pd.read_csv(out/f'{mode}-hits.csv.gz').set_index(keys).sort_index()
    assert result.index.is_unique and result.index.equals(hits.index)
    from tx_ensemble_widths import enacted
    for (swing,contest),sub in result.groupby(level=['swing','contest']):
        threshold=[enacted.at[(swing,contest,w),'continuous_gain'] for w in WIDTHS]
        assert np.array_equal(sub.to_numpy()>=threshold,hits.loc[sub.index].to_numpy())
    result.to_csv(out/f'{mode}-gains.csv.gz',compression={'method':'gzip','mtime':0})

def summarize():
    gains=pd.concat([pd.read_csv(out/f'{m}-gains.csv.gz') for m in ('original','refined')])
    counts=pd.read_csv(out/'counts.csv')
    for idx,r in counts.iterrows():
        part=gains[gains.ensemble==r.ensemble.split('-')[0]]
        if r.ensemble=='original-70000':part=part[part.step<70000]
        if r.cohort!='Pooled':part=part[part.cohort==r.cohort]
        x=part[(part.swing==r.swing)&(part.contest==r.contest)].pivot(index='seed',columns='step',values=str(r.width)).to_numpy()
        assert np.isfinite(x).all() and x.size==r.draws and (x>=r.enacted).sum()==r.hits
        ess=float(az.ess(x,method='tail'))
        assert np.isfinite(ess) and ess>0
        counts.loc[idx,'gain_tail_ess']=ess
        if r.hits==0:counts.loc[idx,'approx_upper_95_pct']=300/ess
    counts.to_csv(out/'zero-count-bounds.csv',index=False)

if __name__=='__main__':
    if sys.argv[1]=='summarize': summarize()
    else: collect(sys.argv[1])
