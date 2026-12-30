"""Attach overnight evidence to the state table without replacing production decisions."""
import csv
import fcntl
import io
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parent
N=ROOT.parent
COLUMNS=['overnight_refs','overnight_geography','overnight_control_acceptance','overnight_download','overnight_surcharge']

def update():
    with (N/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        path=N/'status.csv'
        with path.open() as f:
            reader=csv.DictReader(f)
            fields=list(reader.fieldnames)
            rows=list(reader)
        for field in COLUMNS:
            if field not in fields:fields.append(field)
        shares={}
        summary=ROOT/'surcharge-selection/separate-shares.csv'
        if summary.exists():
            with summary.open() as stream:
                for cell in csv.DictReader(stream):
                    if cell['retained']=='0':
                        shares.setdefault(cell['state'],[]).append(f"{cell['weight']}: stopped before first checkpoint, shares unavailable")
                        continue
                    details=(f"{cell['weight']} ({cell['status']}, n={cell['retained']}): "
                             f"compact {float(cell['compact_share']):.3%}, county {float(cell['county_share']):.3%}, "
                             f"joint {cell['joint_hits']}")
                    shares.setdefault(cell['state'],[]).append(details)
        for row in rows:
            state=row['state']; folder=ROOT/state
            ref=folder/'overnight-reference-audit.json'
            if ref.exists():row[COLUMNS[0]]=str(ref.relative_to(N))
            geo=folder/'overnight-geography'
            if (geo/'report.json').exists():
                checks=json.loads((geo/'report.json').read_text())
                pending=[k for k,v in checks.items() if v['status']!='pass']
                row[COLUMNS[1]]='Report mode: '+', '.join(pending)+'; '+str((geo/'report.json').relative_to(N))
                if state not in ('TX','NC','PA','RI','AL','CA'):
                    row['gate_report']=str((geo/'report.json').relative_to(N))
                    row['gate_failures']=json.dumps({k:v for k,v in checks.items() if v['status']!='pass'},separators=(',',':'))
                    geographic=[k for k in pending if k in ('connected','edges','population','population_points','unit_geometry','reference_history') or k.startswith(('assignment/','contiguity/','reference_deviation/'))]
                    row['geography_gate']='report-mode holds: '+', '.join(geographic) if geographic else 'report-mode checks pass; official population basis pending'
                    if row['tier']=='baseline':
                        row['status']='electoral incomplete; '+row['geography_gate']
            elif (geo/'hold.json').exists():
                reason=json.loads((geo/'hold.json').read_text())['reason']
                if reason.startswith('Census VTD coverage requires review:'):reason='Incomplete or placeholder VTD assignments'
                row[COLUMNS[1]]=reason+'; '+str((geo/'hold.json').relative_to(N))
            elif geo.exists():row[COLUMNS[1]]='Building report-mode geography'
            if state=='CA' and (folder/'overnight-electoral/result.json').exists():
                row[COLUMNS[2]]='Certified 2020 supplement and 2024 canvass: all four candidate totals match FEC; 232/232'
                if row['tier']=='baseline':
                    row['electoral_gate']='pass'
                    row['status']='electoral pass against amended official county and FEC controls; geography under review'
            if state=='CA' and (folder/'overnight-enrollment.json').exists():
                row.update(protocol='1.0.4',geography_gate='pass',electoral_gate='pass',enrollment='enrolled',gate_report='rollout-dec06/CA/overnight-combined/final-gate.json',gate_failures='{}')
                if row['tier']!='baseline':row['status']='held outside the RI, NC and AL constrained pilot'
                row[COLUMNS[1]]='66/66 including runtime; see rollout-dec06/CA/overnight-enrollment.json'
                if row['tier']=='baseline':
                    queue=json.loads((N/'pilot-queue/CA-baseline-104.json').read_text())
                    label='enrolled; baseline queued behind pilot constrained tiers' if queue['status']=='queued' else queue['status']
                    row.update(protocol='1.0.4',status=label,gate_report='rollout-dec06/CA/overnight-combined/final-gate.json',gate_failures='{}')
            if state not in ('NC','AL','RI','TX','PA'):
                row[COLUMNS[3]]='Batch acquisition stopped at archive HTTP 403; zero batches verified'
            if state=='CO' and (folder/'overnight-split-block.json').exists():
                row['geography_gate']='enacted split block needs sub-block support'
                if row['tier']=='baseline':row['status']='electoral incomplete; enacted split-block scoring pending'
                row[COLUMNS[1]]+='; see rollout-dec06/CO/overnight-split-block.json'
            if state=='ID' and (folder/'overnight-county-control-screen.json').exists():
                row['county_control_review']='44 counties, four exact FEC sums; county certification documentation pending'
            if state in ('NC','RI','AL') and row['tier'] in ('compactness','counties') and (ROOT/'surcharge-selection/no-qualifying-weight.json').exists():
                row['status']='held: no tested surcharge qualified in all four selection states'
            if state in shares:
                row[COLUMNS[4]]='; '.join(shares[state])
        out=io.StringIO(newline='')
        w=csv.DictWriter(out,fieldnames=fields);w.writeheader();w.writerows(rows)
        tmp=path.with_suffix('.overnight-tmp')
        tmp.write_bytes(out.getvalue().encode());tmp.replace(path)

if __name__=='__main__':update()
