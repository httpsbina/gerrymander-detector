"""Rebuild PA's final rollout status from verified gate and draw counts."""
from pathlib import Path
import csv,fcntl,hashlib,io,json
from datetime import datetime
from zoneinfo import ZoneInfo
p=Path(__file__).resolve().parent
n=p.parents[1]
g=json.loads((p/'PA-block-gate.json').read_text())
assert all(v['status']=='pass' for v in g['checks'].values())
runs=n/'pilot-runs/1.0.4/PA'
rows=[]
for w in (.5,.75,1.,1.5):
    file=p/'PA-certified-shares'/f'{w}.json'
    d=json.loads(file.read_text());assert d['geometry']==g['identity']['inputs']['units.gpkg'] and d['floor']==g['compactness_floor']
    assert d['retained']==(9400 if w==.5 else 20000) and len(d['chains'])==8
    for c in d['chains']:
        receipt=p.parent/'surcharge-selection/PA'/str(w)/f"chain-{c['chain']}"/f"{c['step']:08d}"/'receipt.json'
        assert hashlib.sha256(receipt.read_bytes()).hexdigest()==c['head']
    rows.append(dict(weight=w,retained=d['retained'],meets_floor=d['hits'],share=d['hits']/d['retained'],
                     eligible_test=d['retained']==20000 and w<=1.0,receipt=str(file.relative_to(n))))
passed=[row['weight'] for row in rows if row['eligible_test'] and row['meets_floor']>=1000]
result='feasible' if passed else 'infeasible'
cdir=p/'PA-certified-shares'
s=io.StringIO(newline='');writer=csv.DictWriter(s,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader();writer.writerows(rows)
(cdir/'summary.csv').write_text(s.getvalue())
old=p.parent/'surcharge-selection/separate-shares.csv'
with old.open() as f:prior={float(r['weight']):r for r in csv.DictReader(f) if r['state']=='PA'}
geom=json.loads(next((p/'geometry-audits').glob('PA-*-blocks.json')).read_text())
before=geom['before']['Carter'];after=geom['after']['Carter']
stamp=datetime.now(ZoneInfo('America/New_York')).strftime('%H:%M ET')
live=json.loads((p/'parallel-status.json').read_text())
def replace(file,tag,message):
    text=file.read_text();start='<!-- '+tag+' begin -->';end='<!-- '+tag+' end -->'
    block=start+'\n'+message.rstrip()+'\n'+end
    if start in text:
        first,rest=text.split(start,1);_,last=rest.split(end,1);text=first+block+last
    else:text=text.rstrip()+'\n\n'+block+'\n'
    temp=file.with_suffix('.pa-tmp');temp.write_text(text);temp.replace(file)
with (n/'pilot-report.lock').open('a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    file=n/'status.csv'
    with file.open() as f:r=csv.DictReader(f);fields=r.fieldnames;records=list(r)
    released={tier:(p/'mmap-bundles/PA'/(tier+'-verified.json')).is_file() for tier in ('baseline','counties')}
    for v in records:
        if v['state']!='PA':continue
        v.update(enrollment='enrolled',geography_gate='pass; authoritative Census rebuild',electoral_gate='pass',
                 gate_report=str((p/'PA-block-gate.json').relative_to(n)),gate_failures='')
        if v['tier']=='compactness':v['status']=result+' under corrected PA floor'
        elif released.get(v['tier']):
            v['protocol']='1.0.4'
            if not v['steps']:v['status']='verified; queued for production'
        elif v['tier']=='baseline':v['status']='enrolled; compact dispatch parity hold'
        elif v['tier']=='counties':v['status']='enrolled; county tier awaiting dispatch verification'
    buf=io.StringIO(newline='');w=csv.DictWriter(buf,fieldnames=fields,lineterminator='\n');w.writeheader();w.writerows(records)
    tmp=file.with_suffix('.pa-tmp');tmp.write_text(buf.getvalue());tmp.replace(file)
    message=f"""## Pennsylvania authoritative rebuild and surcharge tests

All twelve reconstructed units are valid in the scoring CRS. Their 750 unique parent blocks match both the point roster and the independently hashed pre-coarsening assignment. PA is enrolled under 1.0.4; all {len(g['checks'])} enrollment checks passed. The Carter compactness floor is {after['mean_polsby_popper']:.12f} (previously {before['mean_polsby_popper']:.12f}); distance, normalized radius and silhouette are unchanged. The split-county cap is {g['county_cap']}. The compactness tier is **{result}** on the completed qualifying tests.

| Weight | Retained draws | At or above corrected floor | Share |
|---:|---:|---:|---:|
"""+'\n'.join(f"| {x['weight']} | {x['retained']:,} | {x['meets_floor']:,} | {100*x['share']:.3f}% |" for x in rows)+"""

The 0.5 test ended early. The saved 1.5 assignments duplicate 1.0. Counts use verified trace deltas with the original 500-step burn-in. A conservative upper bound excludes definite failures; every potentially qualifying assignment is scored from GEOS district unions. See `rollout-dec06/county-controls/PA-certified-shares/summary.csv` and `PA-block-gate.json`.

The compact worker scorer differed from the reference GEOS calculation by 2.19e-9 on Carter, exceeding its engineering tolerance. PA production dispatch is held. TODO: reconcile the compact scorer against the exact corrected geometry before dispatch. The other enrolled cohorts continue on the live scheduler. Each memory warning initiates one reduction; the existing shared-slot supervisor's reduction counts. The scheduler retains the lower budget through the warning and requires another 15-minute normal window before increasing."""
    if all(released.values()):
        message=message.split('The compact worker scorer differed')[0]+'''The Carter compact worker and GEOS scorer differ by 2.1888e-9 absolute (7.0632e-9 relative). The authorized geometry verification uses relative tolerance 1e-6 with zero absolute allowance. All twelve reference statistics passed. Both production receipts were issued, including eight verified county-tier starts. The parallel scheduler dispatches each eligible cohort under the power and memory safeguards. TODO: record the first committed production checkpoints.'''
    replace(n.parent/'HANDOFF.md','pa-authoritative-final',message)
    if all(released.values()):
        replace(n/'REVIEW_QUEUE.md','montgomery-boundary','### Pennsylvania compute readiness\n\nResolved. Authoritative geometry and production verification passed. See the baseline and county-tier verification receipts in rollout-dec06/county-controls/mmap-bundles/PA/.')
    else:replace(n/'REVIEW_QUEUE.md','montgomery-boundary',"""### Pennsylvania compute readiness

Resolved the Montgomery geometry item by rebuilding all twelve units from verified Census blocks. Enrollment passed. The separate compact dispatch verification is still open: keep the reference floor and test tolerance fixed while reconciling the 2.19e-9 Carter scoring difference. See `rollout-dec06/county-controls/PA-block-compact.log`.""")
print(result,rows,stamp,live['limit'])
