"""Publish the screen and preserve concurrent checkpoint updates."""
import csv,io,json,fcntl,os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import geopandas as gp
import pandas as pd
import shapely

p=Path(__file__).resolve().parent
n=p.parents[1];r=p.parent
states=['FL','MA','MD','MI','OH']
receipts=p/'geometry-audits'
pa=next(receipts.glob('PA-*-enacted.json'))
result=json.loads(pa.read_text())
assert result['failing_statistics']==[['Carter','mean_polsby_popper']]
assert len(result['census_dissolve']['blocks'])==62
staged=gp.read_file(result['candidate_file'])
assert len(staged)==12 and staged.is_valid.all()
summary={}
for s in states:
    folder=r/'whole-block-bundles'/s
    units=gp.read_file(folder/'units.gpkg')
    mapping=pd.read_csv(folder/'block_units.csv.gz',dtype=str)
    census=json.loads((r/s/'baf-screen.json').read_text())
    assert len(mapping)==mapping.block.nunique()==census['blocks'] and set(units.unit_id)==set(mapping.unit_id)
    checks=json.loads((folder/'report.json').read_text())
    relevant={k:v for k,v in checks.items() if k in ('unit_geometry','edges','connected','reference_history','population_points') or k.startswith(('assignment/','contiguity/','reference_deviation/'))}
    assert relevant and all(v['status']=='pass' for v in relevant.values())
    assert json.loads((receipts/f'{s}.json').read_text())['status']=='valid'
    summary[s]=dict(units=len(units),blocks=len(mapping),bundle=str(folder.relative_to(n)),projected_polygons='pass',geometry_checks=relevant,scope='report-mode units; population weights in this build are PL 94-171')
(p/'five-state-geography.json').write_text(json.dumps(summary,indent=2)+'\n')
stamp=datetime.now(ZoneInfo('America/New_York')).strftime('%Y-%m-%d %H:%M ET')
live=json.loads((p/'parallel-status.json').read_text())
def save(file,data):
    tmp=file.with_suffix(file.suffix+'.geometry-tmp');tmp.write_text(data);tmp.replace(file)
def section(file,marker,body):
    a='<!-- '+marker+' begin -->';b='<!-- '+marker+' end -->';text=file.read_text()
    entry=a+'\n'+body.strip()+'\n'+b
    if a in text:
        head,tail=text.split(a,1);_,end=tail.split(b,1);text=head+entry+end
    else:text=text.rstrip()+'\n\n'+entry+'\n'
    save(file,text)
with (n/'pilot-report.lock').open('a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    a=dict(result,state='PA',source=str(p/'followup-bundles/PA'),status='held')
    save(receipts/'PA.json',json.dumps(a,indent=2)+'\n')
    table=n/'status.csv'
    with table.open() as f:
        reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
    for row in rows:
        st=row['state']
        if st in states:
            row.update(projected_unit_repair='pass; rollout-dec06/county-controls/geometry-audits/'+st+'.json',
                       overnight_geography=summary[st]['bundle']+'/report.json',geography_gate='unit geometry and topology pass (report mode)')
        elif st=='PA':
            row.update(enrollment='blocked',status='held at enacted-map geometry screen',geography_gate='Carter mean Polsby-Popper changes 1.5586% (strict limit 0.1%)',
                       projected_unit_repair=str(pa.relative_to(n)))
    buf=io.StringIO(newline='');w=csv.DictWriter(buf,fieldnames=fields,lineterminator='\n');w.writeheader();w.writerows(rows);save(table,buf.getvalue())
    section(n/'REVIEW_QUEUE.md','montgomery-boundary',"""### Pennsylvania enacted-map repair screen

The Census dissolve is valid. Independent source-unit and point rosters identify the same 62 blocks. With the eleven previously accepted repairs, the Carter mean Polsby–Popper falls from 0.31648243 to 0.31154966 (1.5586% relative). The target block dissolve alone changes mean Polsby–Popper by 0.0863%; the eleven earlier repairs alone change it by 1.4864%. The other three geographic statistics are identical. Retain all twelve candidates and hold 1.0.4 enrollment. Compare district seams against the official Carter boundaries in districts 1, 4 and 5 before proposing a correction. The receipt and district-level comparison are in `rollout-dec06/county-controls/geometry-audits/PA.json` and `PA-committed-repairs-comparison.json`.""")
    section(n/'REVIEW_QUEUE.md','five-geographies',"""The December 8 whole-block bundles clear the earlier missing-unit, missing-rook, missing-point and reference geometry items for FL, MA, MD, MI and OH. See `rollout-dec06/county-controls/five-state-geography.json`. Integrate electoral controls and verify the official congressional balance population before production enrollment.""")
    section(n.parent/'HANDOFF.md','enacted-repair-dec08',f"""## December 8 enacted-map geometry decision

{stamp}. The Montgomery unit now has a valid dissolve of its 62 Census blocks. In the same scoring projection as the original, all twelve candidate polygons are valid. Mean Carter Polsby–Popper changed from 0.31648243 to 0.31154966 (−1.5586%). The target block dissolve alone changes mean Polsby–Popper by 0.0863%; the eleven earlier repairs alone change it by 1.4864%. Distance, normalized RMS radius and silhouette are identical. PA stays held at the new strict 0.1% enacted-map gate. See `{pa.relative_to(n)}`, the adjacent candidate GeoPackage, and `rollout-dec06/county-controls/PA-committed-repairs-comparison.json`. The gate evaluates every enacted map and every protocol geographic statistic. PA’s separate legacy result remains 48/48 at 40,000 and 45,000.

All five whole-block unit bundles passed polygon, projected validity, graph and enacted-reference contiguity checks. Unit counts: FL 8,810; MA 2,199; MD 2,476; MI 5,647; OH 11,030. Kept multipart blocks whole and verified full block coverage. Florida’s unit graph uses the documented year-round Garden Key–Key West ferry. See `rollout-dec06/county-controls/five-state-geography.json` for per-state receipts. The five builds are report mode on PL resident counts.

The parallel scheduler reached a limit of five on the dedicated adapter, then reduced the limit when pressure reached 2. Latest sampled pressure {live['pressure']}, charge {live['battery']}%, limit {live['limit']}, {len(live['workers'])+live['existing_workers']} workers. The guard remains active. Tests passed: 29 protocol, 4 geometry. TODO: compare the three changed PA districts with the official boundaries, integrate the five geography bundles with the electoral data and official population bases, and continue the guarded ramp.""")
print(summary.keys(),stamp)
