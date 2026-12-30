"""Enroll the Texas production bundle only after certified county controls pass."""
import json
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

from campaign import read
from compact_dispatch import OUT,RUNS,verified
from mac_sweep import host_sample
from pilot_queue import atomic_text
from protocol import HERE,P,digest
from state_capacity import sweep

def accept_controls(data,controls,inbox):
    path=inbox/'county_returns.csv'
    receipt=inbox/'county_returns.csv.receipt.json'
    if not path.is_file():return 'county_returns' in controls['sources']
    if not receipt.is_file():return False
    evidence=read(receipt)
    url=urlsplit(evidence['url'])
    host=url.hostname or ''
    if url.scheme!='https' or not any(host==h or host.endswith('.'+h) for h in ('sos.texas.gov','sos.state.tx.us','elections.texas.gov')):
        raise ValueError('Texas county export needs official canvass provenance')
    if digest(path)!=evidence['sha256']:raise ValueError('Texas county export hash mismatch')
    datetime.fromisoformat(evidence['retrieved'].replace('Z','+00:00'))
    # Publish the immutable file before the controls pointer; the existing
    # placeholder and earlier report-mode evidence remain available.
    name='certified-counties-'+evidence['sha256']+'.csv'
    target=data/name
    if controls['sources'].get('county_returns',{}).get('file')==name and target.is_file() and digest(target)==evidence['sha256']:return True
    if not target.exists():shutil.copyfile(path,target)
    if digest(target)!=evidence['sha256']:raise ValueError('Copied controls hash mismatch')
    controls['files'][name]=evidence['sha256']
    controls['sources']['county_returns']=dict(file=name,url=evidence['url'],retrieved=evidence['retrieved'])
    atomic_text(data/'controls.json',json.dumps(controls,indent=2))
    return True

def prepare():
    source=HERE/'pilot-data/TX'
    inbox=HERE/'pilot-inputs/TX'
    state=OUT/'TX'
    runs=RUNS/P['version']/'TX'/'baseline'
    if (runs/'identity.json').is_file() and (state/'compact/selection.json').is_file():return True
    controls=read(source/'controls.json')
    if not accept_controls(source,controls,inbox):
        status=HERE/'rollout-dec06/baseline-only/TX-inputs.json'
        message=json.dumps(dict(status='awaiting certified county controls',
                    inbox=sorted(p.name for p in inbox.iterdir())),indent=2)
        if not status.is_file() or status.read_text()!=message:atomic_text(status,message)
        return False
    state.mkdir(parents=True,exist_ok=True)
    report=HERE/'rollout-dec06/TX/enrollment-103.json'
    from rollout_guard import safe_command
    result=safe_command([sys.executable,str(HERE/'campaign.py'),'gate','TX','baseline',str(source.parent),str(RUNS)],state/'production-gate.log',capture=True)
    if result.returncode:
        raise ValueError('Texas full gate did not pass; see TX/production-gate.log')
    enrollment=json.loads(result.stdout)
    atomic_text(report,json.dumps(enrollment,indent=2))
    if not (state/'bundle/manifest.json').exists():
        safe_command([sys.executable,str(HERE/'compact_runtime.py'),'TX',str(state/'bundle')],state/'build.log')
    if not (state/'matched.json').exists():
        safe_command([sys.executable,str(HERE/'validate_baseline_replay.py'),'TX',str(state)],state/'validation.log')
    selection=sweep('TX',[6,12,15],state/'bundle')
    if not selection['workers']:raise RuntimeError('No qualifying TX production benchmark')
    data,ident,receipt=verified('TX')
    runs.mkdir(parents=True,exist_ok=True)
    ledger=receipt['adjustments']
    prefix=runs.parent/'enrollment'/ident['inputs']['controls.json']/ledger['file']
    if digest(prefix)!=ledger['sha256']:raise ValueError('Invalid production allocation ledger')
    shutil.copyfile(prefix,runs/ledger['file'])
    atomic_text(runs/'gate.json',json.dumps(dict(adjustments=ledger,reconciliation=receipt['reconciliation'],
        population_deviations=data.deviations,pp_floor=data.pp_floor,county_cap=data.split_cap),indent=2))
    if (runs/'identity.json').exists() and read(runs/'identity.json')!=ident:raise ValueError('Different TX identity')
    atomic_text(runs/'identity.json',json.dumps(ident,indent=2))
    return True
