"""Reconstruct the Ohio control using only the certified state archive and FEC."""
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path

here = Path(__file__).resolve().parent
src = here.parent/'county-controls/bundles/IN'
out = here/'residual-inputs/IN'
out.mkdir(parents=True,exist_ok=True)
def read(path):
    with path.open(encoding='cp1252',newline='') as f:
        return list(csv.DictReader(f))
def write(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def link(p):
    dst=out/p.name
    if not dst.exists():
        dst.symlink_to(os.path.relpath(p,out))
    assert dst.resolve()==p.resolve()
ctrl=json.loads((src/'controls.json').read_text())
assert json.loads((here/'IN-archive-settings.json').read_text())['Root']['Certified']=='T'
for name in ctrl['files']:
    if name not in ('county_returns.csv','IN-county-sources.csv'):link(src/name)
rows=[r for r in read(src/'countypres_2000-2024.csv') if r['year']=='2020' and r['state_po']=='IN']
fips={r['county_name'].lower().replace(' ','').replace('.',''):r['county_fips'] for r in rows}
lookup={'Republican':'R','Democratic':'D'}
totals=defaultdict(int)
with (here/'IN-AllOfficeResults.csv').open(encoding='cp1252',newline='') as f:
    for r in csv.DictReader(f):
        if r['Office']=='US President & Vice President' and r['PoliticalParty'] in lookup:
            county=fips[r['ReportingCountyName'].lower().replace(' ','').replace('.','')]
            totals[county,lookup[r['PoliticalParty']]]+=int(r['TotalVotes'])
assert len(totals)==184
controls=read(src/'county_returns.csv')
ledger=read(src/'IN-county-sources.csv')
fec=ctrl['certified_votes']
comparison=[]
for r in controls:
    for party in ('D','R'):
        field='pres2020_'+party
        county=r['county']
        total=totals[county,party]
        value=total if county!='18115' else fec[field]-sum(v for (c,p),v in totals.items() if c!=county and p==party)
        comparison.append(dict(county=county,party=party,archive=total,MEDSL=int(r[field]),control=value))
        r[field]=value
assert [r['control'] for r in comparison if r['county']=='18115']==[750,2392]
for party in ('D','R'):
    assert sum(r['control'] for r in comparison if r['party']==party)==fec['pres2020_'+party]
for r in ledger:
    if r['year']=='2020':
        k=(r['county'],r['party']);v=next(x['control'] for x in comparison if (x['county'],x['party'])==k)
        r.update(count=v,method='FEC minus 91 certified county returns' if k[0]=='18115' else 'Indiana certified archive',source='FEC and Indiana Election Division' if k[0]=='18115' else 'Indiana Election Division')
write(out/'county_returns.csv',controls);write(out/'IN-county-sources.csv',ledger)
write(out/'IN-2020-crosscheck.csv',comparison)
base='https://enr.indianavoters.in.gov/archive/2020General/'
for name,rel in [('IN-archive-settings.json','data/settings.json'),('IN-AllOfficeResults.csv','download/AllOfficeResults.csv')]:
    link(here/name)
    url=base+rel
    (here/(name+'.receipt.json')).write_text(json.dumps(dict(url=url,retrieved='2026-12-09',sha256=digest(here/name)),indent=2)+'\n')
    ctrl['sources'][name]=dict(url=url,file=name)
ctrl['sources']['county_returns'].update(url=base+'download/AllOfficeResults.csv',note='2020 state archive, Ohio by FEC residual; 2024 MEDSL')
for name in ['IN-archive-settings.json','IN-AllOfficeResults.csv','IN-2020-crosscheck.csv','county_returns.csv','IN-county-sources.csv']:
    ctrl['files'][name]=digest(out/name)
(out/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
print([r for r in comparison if r['archive']!=r['MEDSL']][:20])
