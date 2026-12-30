"""Import verified unchanged NC samples into 1.0.3 with an explicit per-segment origin."""
from pathlib import Path
import fcntl,json,os,shutil,sys,tempfile
R=Path(__file__).resolve().parent
N=R.parent
sys.path.insert(0,str(N))
from campaign import read,dump,segments,seed
from protocol import digest
old=N/'pilot-runs/1.0.2/NC/baseline'
new=N/'pilot-runs/1.0.3/NC/baseline'
prior=read(old/'identity.json')
gate=read(R/'NC/enrollment-103.json')
ident=gate['identity']
assert ident['inputs']==prior['inputs'] and ident['config']==prior['config']
assert all(ident[k]==prior[k] for k in ('versions','python','config_sha256'))
delta={k for k in set(prior['protocol'])|set(ident['protocol']) if prior['protocol'].get(k)!=ident['protocol'].get(k)}
assert delta<={'version','statewide_only','statewide_only_allocation'},delta
assert 'statewide_only' not in read(N/'pilot-data/NC/controls.json')['sources']
assert not list(old.glob('audits/*/decision.json'))
orig=old/'block-adjustments.csv.gz';assert digest(orig)==gate['adjustments']['sha256']
with (old/'wave.lock').open() as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with tempfile.TemporaryDirectory(dir=new.parent) as tmp:
        stage=Path(tmp)/'baseline';stage.mkdir()
        dump(stage/'identity.json',ident)
        shutil.copyfile(orig,stage/orig.name)
        shutil.copyfile(old/'gate.json',stage/'gate.json')
        heads={}
        for c in sorted(old.glob('chain-*')):
            n=int(c.name[6:]);end=max([int(x.name) for x in c.iterdir() if x.name.isdigit()],default=0)
            lineage=dict(run=prior,tier='baseline',chain=n,seed=seed('NC','baseline',n))
            migrated=dict(lineage,run=ident)
            head=None
            for part,previous_hash in segments(c,end,lineage):
                dest=stage/c.name/part.name;dest.mkdir(parents=True)
                receipt=read(part/'receipt.json')
                for file,h in receipt['files'].items():shutil.copyfile(part/file,dest/file)
                receipt.update(identity=migrated,parent=head,origin={'protocol':'1.0.2','receipt_sha256':previous_hash})
                dump(dest/'receipt.json',receipt)
                head=digest(dest/'receipt.json')
            list(segments(stage/c.name,end,migrated))
            heads[c.name]=dict(end=end,prior_hash=previous_hash if end else None,new_hash=head)
        dump(stage/'continuation.json',dict(original=str(old),input_hashes=ident['inputs'],differing_protocol_fields=sorted(delta),chains=heads))
        if new.exists():
            assert read(new/'continuation.json')==read(stage/'continuation.json')
        else:stage.rename(new)
print(heads)
