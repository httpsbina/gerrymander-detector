"""Dispatch enrolled Texas cohorts in rotation through the shared Mac compute slot."""
import csv
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

import numpy as np
HERE = Path(__file__).resolve().parent
NATIONAL = HERE.parent.parent
TRIAL = HERE.parent/'surcharge-selection'
RELEASE = TRIAL/'reference-release'
sys.path[:0] = [str(RELEASE), str(NATIONAL)]
import campaign
import locked_method
from mac_sweep import host_sample, priority
from pilot_queue import atomic_text, report
from protocol import Inputs, P, digest, schedule
from start_policy import installed
RUNS = NATIONAL/'pilot-runs'
BASE = RUNS/'1.0.4/TX'
DATA = HERE/'bundles'
TIERS = ('baseline','compactness','counties')

def publish(path, obj):
    if path.exists() and campaign.read(path) != obj:
        raise ValueError(f'Conflicting receipt {path}')
    if not path.exists():
        atomic_text(path,json.dumps(obj,indent=2))

def load_inputs():
    cfg = RELEASE/'states/TX.json'
    data = Inputs(campaign.read(cfg),DATA/'TX')
    ident = campaign.identity(cfg,data)
    gate = campaign.read(HERE/'TX-medsl-gate.json')
    if gate['identity'] != ident or any(x['status']!='pass' for x in gate['checks'].values()):
        raise ValueError('Texas enrollment differs')
    return data,ident

def prepare():
    data,ident = load_inputs()
    trial_bundle = TRIAL/'geography-bundles/TX'
    manifest = campaign.read(trial_bundle/'manifest.json')
    units = trial_bundle/'units.npy'
    assert digest(units)==manifest['arrays'][units.name]
    np.testing.assert_array_equal(np.load(units,allow_pickle=False),data.ids)
    selection = campaign.read(TRIAL/'tier-selection.json')
    weight = locked_method.select(selection['rows'])
    assert weight==selection['weight']==0.75
    row = next(r for r in selection['rows'] if r['state']=='TX' and r['weight']==weight)
    starts = {tier:[] for tier in TIERS[1:]}
    for i,pin in enumerate(row['chains']):
        folder=TRIAL/'TX'/str(weight)/f'chain-{i}'
        occ=folder/'occupancy.json'
        assert digest(occ)==pin
        result=campaign.read(occ)
        source=campaign.read(folder/'00000100/receipt.json')['identity']
        assert source['run']['bundle']==digest(trial_bundle/'manifest.json') and source['chain']==i
        labels=np.full(len(data.ids),-1)
        for part,head in campaign.segments(folder,3000,source):
            pending={t:s for t,s in result['starts'].items() if t in starts and s['receipt']==head}
            if len(starts['compactness'])>i and len(starts['counties'])>i:continue
            with (part/'trace.csv').open() as traces,(part/'deltas.jsonl').open() as deltas:
                for trace,delta in zip(csv.DictReader(traces),deltas,strict=True):
                    for k,v in json.loads(delta).items():labels[int(k)]=v
                    for tier,start in pending.items():
                        if int(trace['step'])!=start['step']:continue
                        np.testing.assert_array_equal(labels,start['labels'])
                        data.audit_assignment(labels)
                        if not data.tier_feasible(labels,tier):raise ValueError(f'Invalid {tier} start {i}')
                        starts[tier].append(dict(**start,trial_sha256=pin))
        assert head==result['head']
    for tier,items in starts.items():
        assert [s['chain'] for s in items]==list(range(8))
        root=BASE/tier;root.mkdir(exist_ok=True,parents=True)
        publish(root/'selection.json',selection)
        publish(root/'start-set.json',dict(state='TX',tier=tier,weight=weight,starts=items))
    publish(HERE/'TX-queued.json',dict(state='TX',tiers=TIERS,selection=digest(TRIAL/'tier-selection.json'),enrollment=digest(HERE/'TX-medsl-gate.json'),queue='mac-isolation.lock',starts_per_constrained_tier=8))

def evidence(root,state,tier,data_root):
    data,ident=load_inputs()
    selection=campaign.read(root/'selection.json')
    assert digest(TRIAL/'tier-selection.json')==campaign.read(HERE/'TX-queued.json')['selection']
    assert selection==campaign.read(TRIAL/'tier-selection.json')
    starts=campaign.read(root/'start-set.json')['starts']
    for i,item in enumerate(starts):
        occ=TRIAL/'TX'/str(selection['weight'])/f'chain-{i}/occupancy.json'
        assert digest(occ)==item['trial_sha256'] and item==dict(**campaign.read(occ)['starts'][tier],trial_sha256=digest(occ))
    assert len(starts)==P['chains']
    ident.update(selection_sha256=digest(root/'selection.json'),start_set_sha256=digest(root/'start-set.json'),surcharge=selection['weight'],dispatch_sha256=digest(Path(__file__)))
    return data,ident,starts

def power_mode(battery):
    connected = battery.get('ExternalConnected')
    name = battery.get('AdapterDetails', {}).get('Name', '').strip()
    if connected and name == '70W USB-C Power Adapter':
        return 'adapter'
    if connected is False:
        return 'battery'
    return 'hold'

def power_reading():
    battery = plistlib.loads(subprocess.check_output(['ioreg','-a','-r','-c','AppleSmartBattery']))[0]
    return power_mode(battery), int(battery['CurrentCapacity'])

def charge():
    mode, percent = power_reading()
    return mode == 'adapter', percent

def serve():
    priority()
    print('Texas queued',os.getpid(),flush=True)
    while True:
        finished=0
        for tier in TIERS:
            root=BASE/tier
            hist=campaign.history(root)
            if hist and campaign.decide(hist)[0] in ('frozen','stalled','did not converge'):
                finished+=1;continue
            end=schedule()[len(hist)]
            chain=next((i for i in range(8) if not (root/f'chain-{i}/{end:08d}/receipt.json').exists()),None)
            with (NATIONAL/'pilot-queue/mac-isolation.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                level,swap=host_sample();time.sleep(2)
                level2,swap2=host_sample();ac,last=charge()
                if not ac or level!=1 or level2!=1 or swap2>swap or shutil.disk_usage(HERE).free<100_000_000_000:continue
                child=subprocess.Popen([sys.executable,'-Bu',__file__,'stage',tier,str(end),str(chain)])
                print(time.time(),tier,chain,end,'starting',last,flush=True)
                keep=subprocess.Popen(['caffeinate','-is','-w',str(child.pid)])
                shed=False
                try:
                    while child.poll() is None:
                        time.sleep(5);ac,now=charge()
                        if child.poll() is None and (not ac or now<last or host_sample()[0]!=1):
                            print(time.time(),'shed',child.pid,last,now,flush=True)
                            child.terminate();child.wait();shed=True;time.sleep(60)
                        last=now
                    if not shed and child.returncode:raise RuntimeError(f'{tier} stage exited {child.returncode}')
                    if not shed and chain is None:
                        decision=campaign.read(root/f'audits/{end:08d}/decision.json')
                        report(RUNS,NATIONAL.parent,'TX',tier,end,f"TX {tier} {decision['status']} at {end}")
                finally:
                    if keep.poll() is None:keep.terminate();keep.wait()
        if finished==len(TIERS):return
        time.sleep(10)

if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare()
    elif sys.argv[1]=='serve':
        with (NATIONAL/'pilot-queue/TX-104.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);serve()
    else:
        tier,end,chain=sys.argv[2:]
        args=['audit' if chain=='None' else 'worker','TX',tier,str(DATA),str(RUNS),'--end',end]
        if chain!='None':args+=['--chain',chain]
        sys.argv=[str(RELEASE/'campaign.py'),*args]
        (BASE/tier).mkdir(exist_ok=True,parents=True)
        with installed(BASE/tier),patch.object(locked_method,'evidence',evidence):
            campaign.main()
