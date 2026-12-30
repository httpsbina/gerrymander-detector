from prepare_electoral import here, r, save, digest, norm
import csv, json, os
from pathlib import Path

src = r / 'county-controls/bundles/NV'
dest = here / 'inputs/NV'
dest.mkdir(exist_ok=True)
archive = r.parent / 'pilot-inputs/NV'
report = archive / '2020-results-abstract.txt'
url = 'https://www.nvsos.gov/SOSelectionPages/results/2020StateWideGeneral/ElectionSummary.aspx'
receipt = archive / '2020-results-abstract.receipt.json'
receipt.write_text(json.dumps(dict(url=url, retrieved_utc='2026-12-11T00:09:44.495Z',
    format='Complete rendered text of official Election Summary accessed through Results Abstract in the in-app browser',
    hashes={p.name:digest(p) for p in [report,report.with_suffix('.rtf')]}),indent=2)+'\n')
text = report.read_text().split('President and Vice President of the United States',1)[1].split('U.S. Representative in Congress',1)[0]
table = [line.split('\t') for line in text.splitlines() if '\t' in line]
assert len(table)==6 and all(len(row)==20 for row in table)
names = table[0][3:]
assert len(set(names))==17
def numbers(row):return [int(v.replace(',','')) for v in row[2:]]
for row in table[1:]:
    total,*counties=numbers(row)
    assert total==sum(counties)
official={party:dict(zip(names,numbers(next(row for row in table if row[0]==candidate))[1:])) for party,candidate in [('D','BIDEN, JOSEPH R.'),('R','TRUMP, DONALD J.')]}
with (src/'countypres_2000-2024.csv').open() as f:
    roster={row['county_fips']:row['county_name'].upper() for row in csv.DictReader(f) if row['state_po']=='NV' and row['year']=='2020'}
ctrl=json.loads((src/'controls.json').read_text())
ledger='NV-county-sources.csv'
def link(p):
    if not (dest/p.name).exists():(dest/p.name).symlink_to(os.path.relpath(p,dest))
for name in ctrl['files']:
    if name not in (ledger,'county_returns.csv'):link(src/name)
rows=list(csv.DictReader((src/'county_returns.csv').open()))
assert {roster[row['county']] for row in rows}==set(names) and len(rows)==17
audit=[]
for row in rows:
    name=roster[row['county']]
    item=dict(county=name)
    for party in ('D','R'):
        key='pres2020_'+party
        item[party+'_official_minus_medsl']=official[party][name]-int(row[key])
        row[key]=official[party][name]
    audit.append(item)
save(here/'NV-2020-comparison.csv',audit)
for key,count in ctrl['certified_votes'].items():assert sum(int(row[key]) for row in rows)==count
save(dest/'county_returns.csv',rows)
rows=list(csv.DictReader((src/ledger).open()))
for row in rows:
    if row['year']=='2020':row.update(count=official[row['party']][roster[row['county']]],method='official results abstract',source=url)
save(dest/ledger,rows)
for p in [report,receipt]:link(p)
for name in ['county_returns.csv',ledger,report.name,receipt.name]:ctrl['files'][name]=digest(dest/name)
ctrl['sources']['county_returns'].update(url=url,by_year={'2020':url,'2024':'https://doi.org/10.7910/DVN/VOQCHQ'})
(dest/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
