"""Pin the approved RI map, run the production gate and score published references."""
import csv,json,os,sys,shutil,subprocess
from pathlib import Path
r=Path(__file__).resolve().parent
n=r.parent
sys.path.insert(0,str(n))
from protocol import Inputs,digest
p=n/'pilot-data/RI'
source=r/'RI/freight-forward-2026.pdf'
assert digest(source)==json.loads(source.with_name(source.name+'.receipt.json').read_text())['sha256']
shutil.copyfile(source,p/source.name)
control=json.loads((p/'controls.json').read_text())
control['files'][source.name]=digest(source)
(p/'controls.json').write_text(json.dumps(control,indent=2)+'\n')
for st in ['RI','AL','NC','TX','PA']:
    if st=='PA':print('PA input inventory',sorted(f.name for f in (n/'pilot-inputs/PA').iterdir()),flush=True)
    file=r/st/'enrollment-103.json'
    prior=r/st/'enrollment-before-pressure.json'
    if file.exists() and not prior.exists():shutil.copyfile(file,prior)
    result=subprocess.run([sys.executable,'-Bu',str(n/'campaign.py'),'gate',st,'baseline',str(n/'pilot-data'),str(n/'pilot-runs')],capture_output=True)
    content=json.loads(result.stdout if result.returncode==0 else result.stderr)
    assert (result.returncode==0)==(st in ('RI','AL','NC'))
    file.write_text(json.dumps(content,indent=2))
    if st in ('RI','AL'):
        data=Inputs(json.loads((n/'states'/f'{st}.json').read_text()),n/'pilot-data'/st)
        records=[]
        for ref,labels in data.refs.items():
            for metric,value in data.score_full(labels).items():records.append(dict(state=st,plan=ref,metric=metric,value=float(value)))
        with (r/st/'enacted-scores.csv').open('w') as out:
            w=csv.DictWriter(out,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
        print(st,data.reference_warnings,flush=True)
