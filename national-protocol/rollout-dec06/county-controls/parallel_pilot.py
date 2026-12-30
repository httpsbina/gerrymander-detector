"""Run independent pilot stages up to the observed charger and memory capacity."""
import csv
import poster_queue as poster
from collections import deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
N=HERE.parent.parent
RUNS=N/'pilot-runs'
BASE=RUNS/'1.0.4'
TRIAL=HERE.parent/'surcharge-selection'
REF=TRIAL/'reference-release'
POP=HERE.parent/'population-release'
sys.path[:0]=[str(REF),str(N)]
from protocol import schedule
from mac_sweep import host_sample, priority
from pilot_queue import report, atomic_text
from tx_pilot import power_reading
from state_feasibility import next_job,TRIALS,TIERS
from analysis_slot import acquire
from redraw_priority import enrolled_order, REDRAW
from adapter_grace import AdapterGrace
from inherited_stage import InheritedStage, psutil
from pressure_inventory import record
from pressure_ramp import PressureWarning, MemoryRecovery
POOL=HERE/'parallel-logs'
TERMINAL={'stalled','frozen','did not converge'}
PYTHON=sys.executable
EASTERN=ZoneInfo('America/New_York')
EXTENDED_START = datetime(2026, 12, 16, 22, 49, tzinfo=EASTERN)
EXTENDED_END = datetime(2026, 12, 17, 10, 30, tzinfo=EASTERN)

def worker_ceiling(instant=None):
    local=datetime.now(EASTERN) if instant is None else instant.astimezone(EASTERN)
    if poster.active(local):return 20
    if datetime(2026, 12, 18, 12, 28, tzinfo=EASTERN) <= local < datetime(2026, 12, 18, 23, tzinfo=EASTERN):
        return 15
    if EXTENDED_START <= local < EXTENDED_END:
        return 15
    return 12 if 9 <= local.hour < 23 else 15


RAMP_SECONDS=120

def baselines():
    with (HERE/'medsl-summary.csv').open() as stream:
        for row in csv.DictReader(stream):
            if row['enrollment']=='enrolled':yield row['state']

def worklist():
    jobs=[('TX','baseline'),('CA','baseline')]
    jobs.extend((s,t) for t in ('compactness','counties') for s in ('RI','NC','AL','TX'))
    if (HERE/'mmap-bundles/PA/baseline-verified.json').exists():jobs.append(('PA','baseline'))
    jobs.extend((s,'baseline') for s in baselines() if s not in ('TX','ID','CA'))
    return deque(dict.fromkeys(jobs))

def pending(state,tier,busy):
    root=BASE/state/tier
    for end in schedule():
        decision=root/f'audits/{end:08d}/decision.json'
        if decision.exists():
            if json.loads(decision.read_text())['status'] in TERMINAL:return None
            continue
        missing=[i for i in range(8) if not (root/f'chain-{i}/{end:08d}/receipt.json').exists()]
        occupied={chain for st,t,chain,_ in busy if (st,t)==(state,tier)}
        if None in occupied:return None
        if not missing:
            return None if occupied else (state,tier,None,end)
        available=[i for i in missing if i not in occupied]
        if available:
            def head(i):
                folder=root/f'chain-{i}'
                return max((int(p.name) for p in folder.iterdir()
                            if p.name.isdigit() and (p/'receipt.json').is_file()), default=0) if folder.is_dir() else 0
            return state,tier,min(available,key=lambda i:(head(i),i)),end
        return None

def california_external():
    # The retiring California controller guards its original child to completion.
    job=json.loads((N/'pilot-queue/CA-baseline-104.json').read_text())
    if job.get('status')!='running':return None
    chain,end=job['chain'],job['end']
    extra=['--chain',str(chain)] if chain is not None else []
    args=[PYTHON,'-Bu',str(HERE.parent/'overnight_baseline_queue.py'),'stage',job['action'],
          'CA','baseline',job['data'],job['runs'],*extra,'--end',str(end)]
    stage=InheritedStage.find(job['pid'],args,BASE/'CA'/'baseline'/f'audits/{end:08d}/decision.json')
    return ('CA','baseline',chain,end) if stage is not None else None

def frozen_baseline(state):
    # The three original national baselines were carried forward under 1.0.3.
    version='1.0.3' if state in ('RI','NC','AL') else '1.0.4'
    audits=RUNS/version/state/'baseline'/'audits'
    latest=max(audits.glob('*/decision.json'),default=None)
    return latest is not None and json.loads(latest.read_text())['status']=='frozen'


def command(key):
    state,tier,i,end=key
    if tier=='feasibility':
        return [PYTHON,'-Bu',str(HERE/'mmap_stage.py'),'feasibility',state,'baseline',str(i)]
    return [PYTHON,'-Bu',str(HERE/'mmap_stage.py'),'stage',state,tier,str(i),str(end)]


def balanced_pick(occupied,failed,blocked=()):
    states=('TX','CA')
    counts={state:sum(1 for s,t,i,_ in occupied if s==state and t=='baseline' and i is not None)
            for state in states}
    for state in sorted(states,key=counts.get):
        if (state,'baseline') in failed:continue
        job=pending(state,'baseline',set(occupied).union(blocked))
        if job is not None:return job,counts
    return None,counts


def successor_states():
    def terminal(st,tier):
        audit=max((BASE/st/tier/'audits').glob('*/decision.json'),default=None)
        if audit is None:return False
        decision=json.loads(audit.read_text())
        return (decision['state']==st and decision['tier']==tier and
                decision['steps']==int(audit.parent.name) and decision['status'] in TERMINAL)
    return poster.successors(terminal)


def successor_job(occupied,failed,blocked):
    for st in successor_states():
        if (st,'baseline') in failed:continue
        if not (HERE/'mmap-bundles'/st/'baseline-verified.json').is_file():continue
        if sum(k[0]==st for k in occupied)>=8:continue
        job=pending(st,'baseline',occupied|blocked)
        if job:return job


def overnight_job(order, tasks, occupied, failed, blocked):
    # Keep the December 29 handoffs ahead of unrelated national work.
    for st,t in [('FL','baseline'),('TX','counties')]:
        if (st,t) in tasks and (st,t) not in failed and (HERE/'mmap-bundles'/st/(t+'-verified.json')).is_file():
            job=pending(st,t,occupied|blocked)
            if job:return job
    replacement=successor_job(occupied,failed,blocked)
    if replacement:return replacement
    priority=('TX','CA','LA','FL','OH','TN','UT')
    active={job[:2] for job in occupied}
    states=[st for st in priority if st in order]
    states.extend(sorted((st for st in order if st not in priority),
                         key=lambda st: not any(state==st for state,_ in active)))
    for state in states:
        frozen=frozen_baseline(state)
        if state in poster.FOLLOWUPS and not frozen:continue
        if frozen and state not in ('RI','NC','AL','TX','PA') and not (TRIALS/state/'result.json').exists():
            excluded={(st,'feasibility') for st in order if st!=state}
            trial=next_job(occupied, failed|excluded)
            if trial is not None and (trial[2] is not None or trial[:2] not in active):
                return trial
        tiers=sorted(TIERS,key=lambda t:(state,t) not in active) if frozen else ('baseline',)
        for tier in tiers:
            if (state,tier) not in tasks or (state,tier) in failed:continue
            if not (HERE/'mmap-bundles'/state/(tier+'-verified.json')).is_file():continue
            key=pending(state,tier,occupied|blocked)
            if key is not None:return key
    return None


def ncrc_job(occupied,failed,blocked):
    def candidate(st):
        if st in ('CA','OH','FL') or (st in ('UT','TN','MI') and not frozen_baseline(st)):
            tiers=('baseline',)
        elif st in ('UT','TN','MI') and not (TRIALS/st/'result.json').exists():
            if (st,'feasibility') in failed:return None
            excluded={(other,'feasibility') for other in enrolled_order() if other!=st}
            trial=next_job(occupied,failed|excluded)
            if trial and trial[0]==st and (trial[2] is not None or
                    not any(x[:2]==trial[:2] for x in occupied)):
                return trial
            return None
        else:
            tiers=sorted(TIERS,key=lambda t:sum(x[:2]==(st,t) for x in occupied))
        for tier in tiers:
            if (st,tier) in failed:continue
            if not (HERE/'mmap-bundles'/st/(tier+'-verified.json')).is_file():continue
            job=pending(st,tier,occupied|blocked)
            if job:return job
    return (poster.select(occupied,candidate,ohio_frozen=frozen_baseline("OH"))
            or successor_job(occupied,failed,blocked))


def yield_slot(job,counts,busy):
    # Only exchange a live chain when the replacement improves the allocation.
    for key in reversed(busy):
        if key[1]=='feasibility' and key[2] is not None:return key
    for key in reversed(busy):
        if key[0] not in counts and key[2] is not None:return key
    for key in reversed(busy):
        state,tier,chain,_=key
        if tier=='baseline' and chain is not None and state in counts and state!=job[0]:
            if counts[state]>counts[job[0]]+1:return key
    return None


def log(event,**fields):
    print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),event=event,**fields)),flush=True)

def guard_observation():
    observations=[]
    with (HERE/'pilot-charge-samples.jsonl').open() as stream:
        for line in stream:
            try:
                row=json.loads(line)
            except json.JSONDecodeError:
                continue
            if 'active' in row:observations.append(row)
    if not observations:return 0,False,0
    last=observations[-1]
    end=datetime.fromisoformat(last['time']).timestamp()
    start=end
    newer=last
    for row in reversed(observations[:-1]):
        t=datetime.fromisoformat(row['time']).timestamp()
        if start-t>35 or row['charge']>newer['charge'] or row['paused']:break
        start=t;newer=row
    return last['active'],time.time()-end<45,end-start

def segment_head(key):
    state,tier,chain,_=key
    folder=(TRIALS/state if tier=='feasibility' else BASE/state/tier)/f'chain-{chain}'
    return max((int(p.name) for p in folder.iterdir() if p.name.isdigit()
                and (p/'receipt.json').is_file()),default=0) if folder.is_dir() else 0


def drain_order(key):
    state,tier,_,_=key
    if tier=='baseline' and state in ('TX','CA'):return 0
    return 1


def sampling_power(mode, pct):
    return mode == 'adapter' or (mode == 'battery' and 50 < pct <= 100)


def launch_ok(mode, pct, pressure, swap, previous_swap):
    return (sampling_power(mode, pct) and pressure == 1
            and previous_swap is not None and swap <= previous_swap)


def interrupted_budget(ceiling, limit, recovery_limit):
    # A second power loss during a guarded ramp does not change the warning cap.
    # A new pressure or charge warning already clears recovery_limit above.
    return min(ceiling, recovery_limit or limit)


def idle_warning_budget(stable, ceiling, recovery_limit):
    # A pressure warning with sampling already off has no worker to shed.
    # Keep any tighter hold and requalify one slot at a time on eligible power.
    return min(ceiling, max(1, stable), recovery_limit or ceiling)


def run():
    priority();POOL.mkdir(exist_ok=True)
    tasks=worklist();busy={};failed=set();window=None;previous=None;prev_swap=None
    external,fresh,first_window=guard_observation()
    limit=max(1,external);stable=0;warning=False
    saved=HERE/'parallel-status.json'
    parked={}
    ca_analysis=None
    ca_attempts=0
    ca_after=0
    draining={}
    if saved.exists():
        prior=json.loads(saved.read_text())
        for entry in prior.get('workers', [])+prior.get('parked', []):
            key=tuple(entry['job'])
            state,tier,chain,end=key
            if tier=='feasibility':
                receipt=TRIALS/state/(f'chain-{chain}/qualifying.json' if chain is not None else 'result.json')
            else:
                receipt=BASE/state/tier/(f'chain-{chain}/{end:08d}/receipt.json' if chain is not None else f'audits/{end:08d}/decision.json')
            stage=InheritedStage.find(entry['pid'],command(key),receipt)
            if stage:
                pool=parked if stage.process.status()==psutil.STATUS_STOPPED else busy
                pool[key]=(stage,stage.pid,None)
                log('continued live stage',job=key,pid=stage.pid)
        limit=max(limit,prior['limit'])
        stable=prior.get('last_stable_budget',min(limit,prior.get('verified_15min_count',0)))
        warning=prior.get('pressure_warning_latched',False)
    last_change=time.monotonic()-min(first_window,900) if fresh else time.monotonic()
    if saved.exists():last_change=time.monotonic() # qualify a full window after takeover
    episode=PressureWarning(warning)
    recovery=MemoryRecovery()
    adapter=AdapterGrace()
    blocked_chains={tuple(k) for k in prior.get("blocked_chains",[])} if saved.exists() else set()
    # Prior 1.0.4 cut-limit holds are eligible for the amended proposal.
    blocked_chains.clear()
    previous_external=external
    prior_total=None
    observed_warning=False
    grace_end=0
    hold_reason=prior.get('ramp_hold') if saved.exists() else None
    ceiling=prior.get('worker_ceiling',worker_ceiling()) if saved.exists() else worker_ceiling()
    recovery_limit=prior.get('recovery_limit',0) if saved.exists() else 0
    request=HERE/'reramp-request'
    if request.exists():
        limit=max(1,len(busy)+external)
        stable=0
        hold_reason=None
        last_change=time.monotonic()
        request.unlink()
        log('requalify ramp',workers=limit)
    def stop(key):
        paused=key in parked
        proc,pid,keep=parked.pop(key) if paused else busy.pop(key)
        if proc.poll() is None:
            proc.terminate()
            if paused and isinstance(proc,subprocess.Popen):
                try:psutil.Process(pid).resume()
                except psutil.NoSuchProcess:pass
            proc.wait()
        if keep and keep.poll() is None:keep.terminate();keep.wait()
    while True:
        now=time.monotonic(); mode,pct=power_reading(); pressure,swap=host_sample()
        own=mode=='adapter'
        powered=sampling_power(mode,pct)
        ncrc=poster.active()
        scheduled=worker_ceiling()
        if scheduled!=ceiling:
            log('scheduled ceiling',previous=ceiling,ceiling=scheduled,active=len(busy)+external)
            ceiling=scheduled
            last_change=now
            stable=min(stable,ceiling)
            if ceiling==15 and pressure==1 and own and not warning:
                hold_reason=None
        limit=min(limit,ceiling)
        grace_expired=adapter.should_stop(own,pct,now)
        power_stop=not powered and (mode=='battery' or grace_expired)
        if (HERE/'all-pairs-exhausted.json').exists():
            for key in list(busy)+list(parked):stop(key)
            atomic_text(HERE/'parallel-status.json',json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),workers=[],worker_ceiling=ceiling,ramp_hold='all adjacent district pairs exhausted',battery=pct,pressure=pressure,own_adapter=own,swap_bytes=swap)))
            time.sleep(5)
            continue
        for route in sorted((HERE/'production-routes').glob('*.json')):
            key=(route.stem,'baseline')
            if key not in tasks and (HERE/'mmap-bundles'/route.stem/'baseline-verified.json').is_file():
                tasks.append(key)
        for tier in ('baseline','counties'):
            if ('PA',tier) not in tasks and (HERE/'mmap-bundles/PA'/(tier+'-verified.json')).is_file():
                tasks.appendleft(('PA',tier))
        for result in sorted(TRIALS.glob('*/result.json')):
            state=result.parent.name
            for tier in TIERS:
                if (state,tier) not in tasks and (HERE/'mmap-bundles'/state/(tier+'-verified.json')).is_file():
                    tasks.append((state,tier))
        for key,(proc,pid,keep) in list(busy.items()):
            code=proc.poll()
            if code is None:continue
            busy.pop(key)
            if keep and keep.poll() is None:keep.terminate();keep.wait()
            state,tier,i,end=key
            if code:
                stage_log=POOL/f'{state}-{tier}-{i}.log'
                exhausted=False
                if i is not None and tier=='baseline' and stage_log.exists():
                    with stage_log.open('rb') as stream:
                        stream.seek(max(0,stage_log.stat().st_size-1024))
                        exhausted=stream.read().rstrip().endswith(b'Could not find a possible cut after 100000 attempts.')
                if exhausted:log('retry legacy stage with 1.0.5 reselection',job=key)
                else:failed.add((state,tier))
                log('stage failure',job=key,exit=code,chain_only=exhausted)
            elif i is None and tier!='feasibility':
                decision=json.loads((BASE/state/tier/f'audits/{end:08d}/decision.json').read_text())
                report(RUNS,N.parent,state,tier,end,f'{state} {tier}: {decision["status"]}, {decision["pass_count"]}/12 statistics passing at {end}')
            log('stage complete',job=key,code=code)
        external,fresh,_=guard_observation()
        # Keep each excess process alive with its RNG in memory after its next commit.
        excess=max(0,external+len(busy)-ceiling)
        candidates=[k for k in reversed(busy) if k[2] is not None]
        candidates.sort(key=drain_order,reverse=True)
        poster_pick=None
        if ncrc and powered and pressure==1 and fresh and not power_stop:
            slots=max(0,min(limit,ceiling)-external)
            if len(busy)<=slots:
                poster_pick=ncrc_job(set(busy),failed,blocked_chains)
            candidates=poster.donors(busy,slots,poster_pick,ohio_frozen=frozen_baseline("OH"),
                                     successors=successor_states())
            excess=len(candidates)
        if powered and pressure==1 and fresh and not power_stop:
            for key in candidates[:excess]:
                head=segment_head(key)
                if head<=draining.setdefault(key,head) or head>=key[3]:continue
                proc,pid,keep=busy[key]
                if proc.poll() is not None:continue
                try:
                    psutil.Process(pid).suspend()
                except psutil.NoSuchProcess:
                    continue
                parked[key]=busy.pop(key)
                log('paused after segment',job=key,pid=pid,head=head)
        draining={k:v for k,v in draining.items() if k in busy and k in candidates[:excess]}
        total=external+len(busy)
        # The legacy pilot can refill its slot between guard samples. Reserve it.
        legacy_ca=california_external()
        committed=max(int(legacy_ca is not None),external)+len(busy)
        limit=min(ceiling,max(limit,external,1))
        drop=own and previous is not None and pct<previous
        if total!=prior_total or drop or pressure!=1 or not fresh or not powered:
            window=now
        if window is None:window=now
        if powered and fresh and pressure==1 and total==limit and now-window>=900 and stable!=total:
            stable=total
            log('stable window',workers=stable,battery=pct,seconds=int(now-window))
        if pressure==2 and not observed_warning:
            record(HERE, 'parallel scheduler')
            grace_end=now+20
        observed_warning=pressure==2
        slot=acquire()
        analysis_active=slot is None
        if slot is not None:slot.close()
        if ca_analysis is not None and ca_analysis.poll() is not None:
            log('CA comparison exit',code=ca_analysis.returncode)
            ca_analysis=None
            ca_after=now+120
        if (ncrc and own and pressure==1 and fresh and not analysis_active and
                not (N/'enacted-results/CA-baseline-provenance.json').exists() and
                ca_analysis is None and ca_attempts<3 and now>=ca_after and
                shutil.disk_usage(HERE).free>=100_000_000_000 and frozen_baseline('CA')):
            with (POOL/'CA-enacted-comparison.log').open('a') as out:
                ca_analysis=subprocess.Popen([PYTHON,'-B',str(HERE/'analysis_slot.py'),
                    '--cap-mib','2048',PYTHON,str(N/'poster_comparisons.py'),'CA','baseline'],
                    stdout=out,stderr=subprocess.STDOUT)
            log('CA baseline comparison',pid=ca_analysis.pid)
            ca_attempts+=1
            analysis_active=True
        event_file=HERE/'analysis-pressure.jsonl'
        recent_exit=event_file.exists() and 0<=time.time()-event_file.stat().st_mtime<=25
        # Give a capped analysis a chance to exit and pressure to recover before
        # charging the warning to the sampling budget.
        analysis_grace=pressure==2 and now<grace_end and (analysis_active or recent_exit)
        held,shed_warning=(limit,False) if analysis_grace else episode.observe(pressure,now,limit,stable,external,previous_external,len(busy))
        warning=episode.active
        previous_external=external
        if pressure==2 and not analysis_grace and power_stop and not total and not parked:
            if not hold_reason or (hold_reason=='memory warning' and recovery_limit):
                recovery_limit=idle_warning_budget(stable,ceiling,recovery_limit)
                hold_reason='memory warning'
        elif drop or (pressure==2 and not analysis_grace):
            recovery_limit=0
        if drop and total:
            hold_reason='falling battery'
        if pressure==2 and not analysis_grace and (not power_stop or total or parked) and hold_reason!='falling battery':
            hold_reason='memory warning'
        if drop or not powered or pressure!=1 or not fresh or (prev_swap is not None and swap>prev_swap):last_change=now
        disk_ok=shutil.disk_usage(HERE).free>=100_000_000_000
        if recovery.ready(now,RAMP_SECONDS,hold_reason,
                          fresh and disk_ok and not drop and not power_stop and
                          launch_ok(mode,pct,pressure,swap,prev_swap)):
            log('automatic memory recovery',workers=total,swap=swap,seconds=RAMP_SECONDS)
            hold_reason=None
            recovery_limit=0
        if not fresh or power_stop or not disk_ok:
            for key in list(busy)+list(parked):stop(key)
            if hold_reason and limit>1:
                recovery_limit=interrupted_budget(ceiling,limit,recovery_limit)
            limit=1
        elif pressure==2 and not drop:
            if shed_warning and busy:
                key=next(reversed(busy));stop(key)
                log('shed once on pressure warning',job=key,limit=held)
            if held!=limit:log('warning hold',limit=held,external=external)
            limit=held
        elif ((drop and own) or pressure not in (1,2)) and busy:
            key=next(reversed(busy));stop(key);limit=max(1,min(limit-1,max(1,external)+len(busy)));last_change=now
            log('shed',job=key,battery=pct,pressure=pressure,existing_workers=external,limit=limit)
        elif launch_ok(mode,pct,pressure,swap,prev_swap):
            ramp_target=min(ceiling,recovery_limit) if hold_reason else ceiling
            if now-last_change>=RAMP_SECONDS and limit<ramp_target and committed>=limit:
                stable=limit;limit+=1;last_change=now
                log('increase limit',limit=limit,battery=pct)
            occupied=set(busy)
            if legacy_ca is not None:occupied.add(legacy_ca)
            paired=None
            if not ncrc and not analysis_active and (BASE/'CA/baseline/audits/00023000/decision.json').is_file():
                paired,counts=balanced_pick(occupied,failed,blocked_chains)
                if paired is not None and committed==limit and not parked:
                    donor=yield_slot(paired,counts,busy)
                    if donor is not None:
                        stop(donor)
                        log('released slot for baseline balance',job=donor,next_job=paired)
            if committed<limit and not analysis_active:
                key=(ncrc_job(occupied,failed,blocked_chains) if ncrc else
                     paired or overnight_job(enrolled_order(), tasks, occupied, failed, blocked_chains))
                if key in parked:
                    proc,pid,keep=parked[key]
                    launch_mode,launch_pct=power_reading()
                    level,used=host_sample()
                    if launch_ok(launch_mode,launch_pct,level,used,swap) and committed<worker_ceiling():
                        if proc.poll() is None:
                            psutil.Process(pid).resume()
                            busy[key]=parked.pop(key)
                            log('resumed after scheduled pause',job=key,pid=pid)
                        else:
                            parked.pop(key)
                    key=None
                if key is not None:
                    state,tier=key[:2]
                    path=POOL/f'{state}-{tier}-{key[2]}.log'
                    startup_slot=acquire()
                    if startup_slot is None:
                        time.sleep(1);continue
                    with startup_slot, path.open('a') as out:
                        launch_mode,launch_pct=power_reading()
                        launch_pressure,launch_swap=host_sample()
                        if committed>=worker_ceiling() or not launch_ok(launch_mode,launch_pct,launch_pressure,launch_swap,swap):continue
                        proc=subprocess.Popen(command(key),stdout=out,stderr=subprocess.STDOUT)
                    keep=subprocess.Popen(['caffeinate','-is','-w',str(proc.pid)])
                    busy[key]=(proc,proc.pid,keep);log('launch',job=key,pid=proc.pid,battery=pct)
                    window=now

        prior_total=total;previous=pct if own else None;prev_swap=swap
        atomic_text(HERE/'parallel-status.json',json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),battery=pct,power_mode=mode,adapter_absent_seconds=0 if own else round(now-adapter.missing_since,1),battery_slot=mode=='battery' and bool(busy),battery_floor=50,own_adapter=own,pressure=pressure,existing_workers=external,limit=limit,worker_ceiling=ceiling,draining=max(0,len(busy)+external-ceiling),ramp_interval_seconds=RAMP_SECONDS,ramp_hold=hold_reason,recovery_limit=recovery_limit,swap_bytes=swap,verified_15min_count=stable,last_stable_budget=stable,pressure_warning_latched=warning,parked=[dict(job=k,pid=v[1]) for k,v in parked.items()],workers=[dict(job=k,pid=v[1]) for k,v in busy.items()],failed=sorted(failed),blocked_chains=sorted(blocked_chains)),indent=2))
        if not ncrc and not busy and not parked and next_job(busy,failed) is None and all((s,t) in failed or pending(s,t,{}) is None for s,t in tasks):return
        time.sleep(1 if committed<limit else 2)
if __name__=='__main__':
    with (N/'pilot-queue/parallel-pilot.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run()
