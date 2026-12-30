"""Run a measured state with mmap scoring and the sealed chain and audit routines."""
import argparse
import csv
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from campaign import audit, decide, history, identity, read, run_chain
from compact_runtime import Compact
from mac_sweep import host_sample, priority, select_workers
from pilot_queue import atomic_text, report
from protocol import HERE, P, digest, schedule
from state_capacity import OUT,host_slot

RUNS=Path(os.environ.get('PEAK_RUN_ROOT',HERE/'pilot-runs'))
QUEUE=Path(os.environ.get('PEAK_QUEUE_ROOT',HERE/'pilot-queue'))
DATA=Path(os.environ.get('PEAK_INPUT_ROOT',HERE/'pilot-data'))
PROJECT=Path(os.environ.get('PEAK_REPORT_ROOT',HERE.parent))


def verified(state):
    folder=OUT/state
    bundle=folder/'bundle'
    validation=read(folder/'matched.json')
    manifest=digest(bundle/'manifest.json')
    if (validation['bundle']!=manifest or validation['draws']<2000 or
            validation['implementation']!=digest(HERE/'compact_runtime.py')):
        raise ValueError('Matched-draw receipt differs from compact build')
    data=Compact(bundle)
    ident=identity(HERE/'states'/f'{state}.json',data)
    enrolled=read(HERE/'rollout-dec06'/state/'enrollment-103.json')
    if enrolled.get('identity')!=ident or not enrolled.get('checks') or any(v['status']!='pass' for v in enrolled['checks'].values()):
        raise ValueError('Enrollment or identity is stale')
    source=DATA/state
    if any(digest(source/name)!=pin for name,pin in ident['inputs'].items()):
        raise ValueError('Input evidence changed after validation')
    return data,ident,enrolled


def stage(state,tier,chain,end,ready,one_segment=False):
    priority()
    data,ident,enrolled=verified(state)
    root=RUNS/P['version']/state/tier
    root.mkdir(exist_ok=True,parents=True)
    with (root/'gate.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (root/'identity.json').exists():
            if read(root/'identity.json')!=ident:raise ValueError('Cannot mix lineages')
        else:
            ledger=enrolled['adjustments']
            src=root.parent/'enrollment'/ident['inputs']['controls.json']/ledger['file']
            if digest(src)!=ledger['sha256']:raise ValueError('Invalid allocation ledger')
            with TemporaryDirectory(dir=root) as temp:
                tmp=Path(temp)/ledger['file']
                shutil.copyfile(src,tmp)
                os.replace(tmp,root/ledger['file'])
            gate=dict(adjustments=ledger,reconciliation=enrolled['reconciliation'],population_deviations=data.deviations,
                      pp_floor=data.pp_floor,county_cap=data.split_cap)
            atomic_text(root/'gate.json',json.dumps(gate,indent=2))
            atomic_text(root/'identity.json',json.dumps(ident,indent=2))
        receipt=OUT/state/'matched.json'
        record=dict(validation=digest(receipt),bundle=digest(OUT/state/'bundle/manifest.json'),
                    implementation=digest(HERE/'compact_runtime.py'),dispatcher=digest(Path(__file__)))
        if (root/'compact-execution.json').exists() and read(root/'compact-execution.json')!=record:
            raise ValueError('Committed compact execution environment differs')
        if not (root/'compact-execution.json').exists():
            # Preserve executable evidence alongside the original mathematical run identity.
            archive=root/'compact-source'/record['implementation']
            archive.mkdir(parents=True,exist_ok=True)
            for source in (HERE/'compact_runtime.py',Path(__file__),receipt,OUT/state/'bundle/manifest.json'):
                atomic_text(archive/source.name,source.read_text())
            atomic_text(root/'compact-execution.json',json.dumps(record,indent=2))
    with (root/'wave.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX if chain is None else fcntl.LOCK_SH)
        prior=history(root)
        if prior and decide(prior)[0] in ('frozen','stalled','did not converge'):return
        if schedule()[len(prior)]!=end:raise ValueError('Off-schedule dispatch')
        if chain is None:
            rec=audit(root,data,ident,tier,end,prior)
            table=root/'audits'/f'{end:08d}'/'diagnostics.csv'
            with table.open() as f:declines=[r['metric'] for r in csv.DictReader(f) if r['ess_decline']=='True']
            report(RUNS,PROJECT,state,tier,end,f"{state} {tier} at {end:,}: {rec['status']}, {rec['pass_count']}/12 statistics pass. ESS declines: {', '.join(declines) or 'none'}.")
        else:
            def mark(phase,step):
                if phase=='commit' and not ready.exists():ready.touch()
            if one_segment:
                folder=root/f'chain-{chain}'
                heads=[int(p.name) for p in folder.glob('[0-9]*') if (p/'receipt.json').is_file()]
                end=min(end,max(heads,default=0)+P['plan_interval'])
            run_chain(root,data,ident,tier,chain,end,mark)


def stage_script(root):
    manifest=root/'compact-execution.json'
    if not manifest.exists():return Path(__file__)
    record=read(manifest)
    saved=root/'compact-source'/record['implementation']/'compact_dispatch.py'
    if digest(saved)!=record['dispatcher']:raise ValueError('Archived dispatcher differs')
    return saved


def hold_start(state,tier,chain,end,stderr):
    from campaign import seed
    dest=OUT/state/'holds'/f'{tier}.json'
    evidence=dict(state=state,tier=tier,chain=chain,end=end,seed=seed(state,tier,chain),
                  log=str(stderr.relative_to(HERE)),log_sha256=digest(stderr),
                  reason='fixed-seed initialization exhausted its balanced cut search')
    atomic_text(dest,json.dumps(evidence,indent=2))
    msg=f"{state} {tier}: chain {chain} could not initialize under the sealed rule. Tier awaiting review; all eight chains required for audit. Receipt {dest.relative_to(HERE)}."
    with (HERE/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with (HERE/'REVIEW_QUEUE.md').open('a') as f:f.write(f'\n- {msg} Review initialization under a prospective method before retrying.\n')
        with (PROJECT/'HANDOFF.md').open('a') as f:f.write(f'\n{msg}\n')
        path=HERE/'status.csv'
        with path.open() as f:
            reader=csv.DictReader(f);fields=reader.fieldnames;records=list(reader)
        import io
        buf=io.StringIO();writer=csv.DictWriter(buf,fieldnames=fields);writer.writeheader()
        for record in records:
            if record['state']==state and record['tier']==tier:record['status']=msg
            writer.writerow(record)
        atomic_text(path,buf.getvalue())


def wave(state,first_batch=False):
    directory=OUT/state/'compact'
    selection=read(directory/'selection.json')
    width=selection['workers']
    if not width:return False
    manifest=digest(OUT/state/'bundle/manifest.json')
    if (selection['state']!=state or selection['bundle']!=manifest or
            select_workers([read(directory/f'{n}-workers.json') for n in selection['counts']])!=width):
        raise ValueError('State benchmark mismatch')
    with (QUEUE/'mac-production.lock').open('a') as host_lock,(QUEUE/f'{state}.lock').open('a') as lock:
        fcntl.flock(host_lock,fcntl.LOCK_EX)
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        owner=QUEUE/f'{state}.owner'
        if owner.exists() and owner.read_text().strip()!='mac':return False
        if not owner.exists():atomic_text(owner,'mac\n')
        tasks=[]
        audits=[]
        for tier in ('baseline',):
            if (OUT/state/'holds'/f'{tier}.json').exists():continue
            root=RUNS/P['version']/state/tier
            prior=history(root)
            if prior and decide(prior)[0] in ('frozen','stalled','did not converge'):continue
            end=schedule()[len(prior)]
            tasks.extend((tier,c,end) for c in range(P['chains']) if not (root/f'chain-{c}'/f'{end:08d}'/'receipt.json').exists())
            audits.append((tier,end))
        if not audits:
            if list((OUT/state/'holds').glob('*.json')):raise RuntimeError(f'{state}: remaining tiers await recorded initialization review')
            return False
        if first_batch:tasks=tasks[:width]
        active={}
        warming=None
        _,swap=host_sample()
        with TemporaryDirectory() as tmp:
            try:
                while tasks or active:
                    time.sleep(.5)
                    level,new=host_sample()
                    can_launch=level==1 and new<=swap
                    swap=new
                    if shutil.disk_usage(HERE).free<100_000_000_000:raise OSError('Disk reserve')
                    for p in list(active):
                        if p.poll() is not None:
                            task,marker=active.pop(p)
                            if warming is p:warming=None
                            if p.returncode:
                                tier,c,end=task
                                stderr=OUT/state/'production-logs'/f'{tier}-{c}-{end}.log'
                                message=stderr.read_text()
                                heads=(RUNS/P['version']/state/tier/f'chain-{c}').glob('[0-9]*/receipt.json')
                                if not any(heads) and ('Could not find a possible cut after 10000 attempts' in message or 'No feasible start within' in message):
                                    hold_start(state,tier,c,end,stderr)
                                    tasks=[job for job in tasks if job[0]!=tier]
                                    continue
                                raise RuntimeError(f'{task} exited {p.returncode}; see {stderr}')
                    if level!=1 and active:
                        p=next(reversed(active))
                        task,marker=active.pop(p)
                        p.terminate();p.wait()
                        marker.unlink(missing_ok=True)
                        tasks.insert(0,task)
                        if warming is p:warming=None
                        continue
                    if warming is not None and active[warming][1].exists():warming=None
                    if can_launch and warming is None and tasks and len(active)<width:
                        tier,c,end=tasks.pop(0)
                        marker=Path(tmp)/f'{tier}-{c}'
                        # Continue only from atomically committed original segment heads.
                        cmd=[sys.executable,str(HERE/'production_entry.py'),'compact-stage',str(stage_script(RUNS/P['version']/state/tier)),'stage',state,'--tier',tier,'--chain',str(c),'--end',str(end),'--ready',str(marker)]
                        if first_batch:cmd.append("--one-segment")
                        log=OUT/state/'production-logs'/f'{tier}-{c}-{end}.log'
                        log.parent.mkdir(exist_ok=True)
                        env=dict(os.environ,PYTHONPATH=str(HERE)+os.pathsep+os.environ.get('PYTHONPATH',''))
                        with log.open('w') as f:
                            p=subprocess.Popen(cmd,env=env,stdout=f,stderr=subprocess.STDOUT)
                        active[p]=((tier,c,end),marker)
                        warming=p
            finally:
                for p in active:
                    if p.poll() is None:p.terminate()
                for p in active:p.wait()
        for tier,end in audits:
            root=RUNS/P['version']/state/tier
            if all((root/f'chain-{c}'/f'{end:08d}'/'receipt.json').exists() for c in range(P['chains'])):
                script=stage_script(root)
                env=dict(os.environ,PYTHONPATH=str(HERE)+os.pathsep+os.environ.get('PYTHONPATH',''))
                subprocess.run([sys.executable, str(script),'stage',state,'--tier',tier,'--end',str(end)],env=env,check=True)
    return True


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['stage','wave','first-batch'])
    parser.add_argument('state',choices=['RI','AL','NC'])
    parser.add_argument('--tier');parser.add_argument('--chain',type=int)
    parser.add_argument('--end',type=int);parser.add_argument('--ready',type=Path)
    parser.add_argument("--one-segment",action="store_true")
    opts=parser.parse_args()
    if opts.action=='stage':stage(opts.state,opts.tier,opts.chain,opts.end,opts.ready,opts.one_segment)
    else:
        with host_slot():wave(opts.state,opts.action=='first-batch')
