"""Publish a copy of every gate disposition alongside the existing tier status, atomically."""
import csv,json,sys,io,os,fcntl
from pathlib import Path
from datetime import datetime
from tempfile import NamedTemporaryFile
ROOT=Path(__file__).resolve().parent
N=ROOT.parent
sys.path.insert(0,str(N))
from gate_checks import inspect
from protocol import P
def replace(p,s):
    with NamedTemporaryFile(mode="w",dir=p.parent,delete=False) as f:
        f.write(s)
    os.replace(f.name,p)
def publish(note):
    with (N/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with (N/'status.csv').open() as f: rows=list(csv.DictReader(f))
        for state in sorted(set(r['state'] for r in rows)):
            folder=ROOT/state
            folder.mkdir(exist_ok=True)
            ctrl=json.loads((N/'states'/f'{state}.json').read_text())
            checks=inspect(ctrl,N/'pilot-data'/state)
            replace(folder/'gate.json',json.dumps(checks,indent=2))
            failures={k:v.get('reason',v.get('dependencies')) for k,v in checks.items() if v['status']!='pass'}
            for r in rows:
                if r['state']!=state:continue
                r['protocol']=P['version']
                r['input_receipts']=','.join(sorted(x.name.removesuffix('.receipt.json') for x in folder.glob('*.receipt.json')))
                stage=folder/'baf-screen.json'
                if stage.exists():
                    audit=json.loads(stage.read_text())
                    r['vtd_coverage']='no Census VTD file' if not audit['member'] else f"{audit['unlisted_blocks']} blocks unassigned, {audit['unlisted_residents']} residents"
                else:r['vtd_coverage']='pending'
                r['registered_block_archives']='pilot raw files verified' if (folder/'gate103.json').exists() else ('2024 candidate block source missing; 2020 RDH listed' if state=='CA' else '2020 and 2024 RDH listed; files pending')
                r['gate_report']=str((folder/'gate.json').relative_to(N))
                r['gate_failures']=json.dumps(failures,separators=(',',':'))
                election={'source/block_votes','source/county_returns','source/pres2020','source/pres2024','county_votes','raw_blocks','block_population'}
                geo={k for k in checks if k in {'units','points','rook','unit_geometry','edges','connected','population','reference_history','population_points','population_spread','identifiers','source/census','source/topology','source/plan_history'} or k.startswith(('assignment/','reference_deviation/','contiguity/'))}
                def disposition(names):
                    if any(checks[k]['status']=='unavailable' for k in names):return 'incomplete'
                    return 'fail' if any(checks[k]['status']=='fail' for k in names) else 'pass'
                r['electoral_gate']=disposition(election)
                r['geography_gate']=disposition(geo)
                prior_status=r['status']
                r['enrollment']='blocked' if failures else 'eligible'
                r['status']=f"electoral {r['electoral_gate']}, geography {r['geography_gate']}"
                draft=folder/'gate103.json'
                r['draft_103_electoral']=disposition(election) if draft.exists() else ''
                if draft.exists() and json.loads(draft.read_text())['county_votes']['status']=='pass':r['draft_103_electoral']='pass'
                if not failures:
                    cli_path=folder/'enrollment-103.json'
                    cli=json.loads(cli_path.read_text()) if cli_path.exists() else {}
                    ident=cli.get('identity',{})
                    import hashlib
                    current=hashlib.sha256((N/'pilot-data'/state/'controls.json').read_bytes()).hexdigest()
                    enrolled=(N/'pilot-runs'/P['version']/state/'enrollment'/current/'block-adjustments.csv.gz').is_file() and cli.get('checks',{}).get('runtime',{}).get('status')=='pass' and ident.get('inputs',{}).get('controls.json')==current
                    r['enrollment']='enrolled' if enrolled else 'eligible'
                    if enrolled and (r['steps'] or prior_status.startswith(('dispatched toward','paused:','paused;','running toward'))):r['status']=prior_status
                    else:r['status']='enrolled; awaiting dispatch' if enrolled else 'enrollment runtime check pending'
        buf=io.StringIO();w=csv.DictWriter(buf,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows);replace(N/'status.csv',buf.getvalue())
        with (N.parent/'HANDOFF.md').open('a') as f:f.write('\n### National pilot · '+datetime.now().astimezone().isoformat(timespec='minutes')+'\n\n'+note+'\n')
if __name__=='__main__':publish(sys.argv[1])
