"""Build once from verified enrollment; sampling processes read only pinned numeric arrays."""
import fcntl, hashlib, importlib.util, json, os, resource, shutil, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
import subprocess
from datetime import datetime, timezone

HERE=Path(__file__).resolve().parent
N=HERE.parents[1]
R=HERE.parent
TRIAL=R/'surcharge-selection'
RUNS=N/'pilot-runs'; CACHE=HERE/'mmap-bundles'
mode,state,tier=sys.argv[1:4]
legacy_tier=state in ('NC','RI','AL') and tier!='baseline'
if legacy_tier:
    release=TRIAL/'tier-release';source=N/'pilot-data';gatefile=R/state/'enrollment-103.json'
elif state=='CA':
    release=TRIAL/'release-src';source=R/'overnight-bundles';gatefile=R/'CA/overnight-enrollment.json'
elif state=='PA':
    release=R/'population-release';gatefile=HERE/'PA-block-gate.json'
    import hashlib
    parent=hashlib.sha256((HERE/'followup-bundles/PA/controls.json').read_bytes()).hexdigest()
    source=HERE/'block-repair-bundles'/parent
elif (HERE/'production-routes'/f'{state}.json').is_file():
    route=json.loads((HERE/'production-routes'/f'{state}.json').read_text())
    release=R/route['release']
    source=R/route['source']
    gatefile=R/route['gate']
elif state in ('NJ','KY'):
    release=R/'population-release';source=HERE/'followup-bundles';gatefile=HERE/f'{state}-followup-gate.json'
else:
    release=TRIAL/'reference-release';source=HERE/'bundles'
    gatefile=HERE/({'WA':'WA-enrollment-dec08.json','ID':'ID-enrollment.json'}.get(state,f'{state}-medsl-gate.json'))
sys.path[:0]=[str(release),str(N)]
import campaign
from protocol import Inputs,P,digest,schedule
from start_policy import installed
from mac_sweep import priority
from pilot_queue import atomic_text
import locked_method
numeric_path=R/'population-release/compact_runtime.py'
spec=importlib.util.spec_from_file_location('pilot_numeric',numeric_path)
numeric=importlib.util.module_from_spec(spec);spec.loader.exec_module(numeric)
folder=CACHE/state
root=RUNS/'1.0.4'/state/tier
bundle=R/'state-capacity'/state/'bundle' if legacy_tier else folder/'bundle'
receipt=folder/(tier+'-verified.json')
def save(path,obj):atomic_text(path,json.dumps(obj,indent=2)+'\n')
def checks(data):
    arrays=[data.pop,data.mass,data.xy,data.distances,data.counties,*data.votes.values()]
    assert all(isinstance(a,np.memmap) and not a.flags.writeable for a in arrays)
    return len(arrays)

GEOMETRY_STATS={'mean_distance_km','normalized_rms_radius','population_silhouette','mean_polsby_popper'}

def prepare():
    comparisons={}
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'build.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if legacy_tier:
            compact,ident,_=locked_method.evidence(root,state,tier,source)
            match=campaign.read(R/'state-capacity'/state/'matched.json')
            assert match['draws']>=2000 and match['bundle']==digest(bundle/'manifest.json')
        else:
            gate=campaign.read(gatefile)
            assert gate['checks'] and all(v['status']=='pass' for v in gate['checks'].values())
            cfg=release/'states'/f'{state}.json'
            raw=Inputs(campaign.read(cfg),source/state);ident=campaign.identity(cfg,raw)
            assert ident==gate['identity']
            if not hasattr(raw,'resident_pop'):
                raw.resident_pop=np.bincount(raw.point_units,weights=raw.mass,minlength=len(raw.pop))
            if not bundle.exists():numeric.build(raw,bundle)
            compact=numeric.Compact(bundle)
            assert compact.hashes==raw.hashes and list(compact.ids)==list(raw.ids)
            for node in raw.graph:
                assert list(raw.graph[node])==list(compact.graph[node])
            for a,b in zip(raw.votes.values(),compact.votes.values()):np.testing.assert_array_equal(a,b)
            for name,labels in raw.refs.items():
                expected=raw.score_full(labels);actual=compact.score(labels)
                assert actual.keys()==expected.keys()
                comparisons[name]={}
                for k,v in expected.items():
                    rtol,atol=(1e-6,0) if k in GEOMETRY_STATS else (1e-10,1e-10)
                    assert np.isfinite(actual[k]) and np.isfinite(v), k
                    np.testing.assert_allclose(actual[k],v,rtol=rtol,atol=atol,err_msg=k)
                    comparisons[name][k]=dict(reference=float(v),compact=float(actual[k]),rtol=rtol,atol=atol)
            if state=='PA' and tier=='counties':
                from pa_county_starts import prepare_starts
                prepare_starts(root,TRIAL,compact,ident,bundle,campaign,locked_method,digest)
            elif tier!='baseline':
                import tx_pilot
                with patch.object(tx_pilot,'load_inputs',return_value=(compact,ident)):
                    _,ident,_=tx_pilot.evidence(root,state,tier,source)
        if (root/'identity.json').exists():assert campaign.read(root/'identity.json')==ident
        extra={}
        if state in ('IL','CT') and tier!='baseline':
            from revised_floor_check import verify
            extra['revised_floor']=verify(state,tier,compact,bundle,TRIAL,root.parent,campaign)
        save(receipt,dict(state=state,tier=tier,identity=ident,arrays=checks(compact),**extra,
             reference_checks=comparisons,manifest=digest(bundle/'manifest.json'),numeric_sha256=digest(numeric_path),
             enrollment_sha256=digest(gatefile),release_sha256=digest(release/'release.json')))
def work():
    priority()
    proof=campaign.read(receipt);ident=proof['identity']
    assert proof['manifest']==digest(bundle/'manifest.json') and proof['numeric_sha256']==digest(numeric_path)
    assert proof['release_sha256']==digest(release/'release.json') and gatefile.is_file() and proof['enrollment_sha256']==digest(gatefile)
    if state in ('IL','CT') and tier!='baseline':
        checked=proof.get('revised_floor',{}).get('start_sets',{})
        available={t for t in ('compactness','counties') if (root.parent/t/'start-set.json').exists()}
        if tier not in checked or set(checked)!=available or any(
                digest(root.parent/t/'start-set.json')!=pin for t,pin in checked.items()):
            raise ValueError('The revised-floor audit must match all available constrained starts')
    if legacy_tier:
        from compact_runtime import Compact
        data=Compact(bundle)
    else:data=numeric.Compact(bundle)
    assert ident['inputs']==data.hashes
    marker=dict(pid=os.getpid(),state=state,tier=tier,manifest=proof['manifest'],mapped_arrays=checks(data),
                rss_peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    marker.update(time=datetime.now(timezone.utc).isoformat(),bundle=str(bundle),
                  chain=sys.argv[4],target=int(sys.argv[5]),
                  rss_KiB=int(subprocess.check_output(['ps','-o','rss=','-p',str(os.getpid())])))
    with (HERE/'worker-starts.jsonl').open('a') as out:
        fcntl.flock(out,fcntl.LOCK_EX)
        print(json.dumps(marker),file=out,flush=True)
    print(json.dumps(marker),flush=True)
    i=None if sys.argv[4]=='None' else int(sys.argv[4]);end=int(sys.argv[5])
    root.mkdir(exist_ok=True,parents=True)
    if tier!='baseline':
        assert ident['selection_sha256']==digest(root/'selection.json') and ident['start_set_sha256']==digest(root/'start-set.json')
        starts=campaign.read(root/'start-set.json')['starts']
        with patch.object(locked_method,'evidence',return_value=(data,ident,starts)):
            return locked_method.execute(source,RUNS,state,tier,end,i)
    with (root/'gate.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (root/'identity.json').exists():assert campaign.read(root/'identity.json')==ident
        else:
            gate=campaign.read(gatefile);entry=gate['adjustments']
            f=root.parent/'enrollment'/ident['inputs']['controls.json']/entry['file']
            assert digest(f)==entry['sha256']
            shutil.copyfile(f,root/entry['file'])
            save(root/'gate.json',dict(adjustments=entry,reconciliation=gate['reconciliation'],population_deviations=data.deviations,pp_floor=data.pp_floor,county_cap=data.split_cap))
            save(root/'identity.json',ident)
    with (root/'wave.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX if i is None else fcntl.LOCK_SH)
        hist=campaign.history(root)
        if hist and campaign.decide(hist)[0] in ('frozen','stalled','did not converge'):return
        assert end==schedule()[len(hist)]
        if i is None:return campaign.audit(root,data,ident,tier,end,hist)
        with installed(root):campaign.run_chain(root,data,ident,tier,i,end)
if __name__=='__main__':
    if mode in ('stage','feasibility'):
        sys.path.insert(0,str(N/'prospective/1.0.5'))
        from pair_reselection import install
        install(campaign,state,'feasibility' if mode=='feasibility' else tier,HERE/'all-pairs-exhausted.json')
    if mode=='feasibility':
        from state_feasibility import run
        priority()
        if tier!='baseline':raise ValueError('Feasibility uses the baseline bundle')
        proof=campaign.read(receipt)
        if (proof['numeric_sha256']!=digest(numeric_path) or proof['enrollment_sha256']!=digest(gatefile)
                or proof['release_sha256']!=digest(release/'release.json')):
            raise ValueError('Baseline verification is stale')
        data=numeric.Compact(bundle)
        chain=None if sys.argv[4]=='None' else int(sys.argv[4])
        run(state,chain,data,proof,bundle,campaign,installed,save)
    elif mode=='prepare':prepare()
    elif mode=='stage':work()
    else:raise ValueError(mode)
