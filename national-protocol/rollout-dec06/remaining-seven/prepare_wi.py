from prepare_electoral import here,r,save,digest,norm
import csv,json,re,os
from pathlib import Path
state='WI'
dest=here/'inputs'/state
dest.mkdir(exist_ok=True)
src=r/'county-controls/bundles/WI'
def link(p):
    out=dest/p.name
    if not out.exists():out.symlink_to(os.path.relpath(p,dest))
ctrl=json.loads((src/'controls.json').read_text())
ledger='WI-county-sources.csv'
for name in ctrl['files']:
    if name not in (ledger,'county_returns.csv'):link(src/name)
roster={}
with (src/'countypres_2000-2024.csv').open() as f:
    for row in csv.DictReader(f):
        if row['year']=='2020' and row['state_po']=='WI':roster[norm(row['county_name'])]=row['county_fips']
counts={}
report=(here/'WI-2020.txt').read_text()
for page in report.split('WEC Canvass Reporting System')[1:]:
    if 'Joseph R. Biden' not in page:continue
    lines=page.splitlines()
    first=next(i for i,line in enumerate(lines) if re.match(r'^(ADAMS|JUNEAU|SHEBOYGAN) ',line))
    names, head=re.split(r' (?=[\d,]+ )',lines[first],maxsplit=1)
    names=norm(names.replace('Office Totals:',''))
    numbers=[head]+[line for line in lines[first+1:] if re.fullmatch(r'[\d, ]+',line)]
    for line in numbers:
        values=[int(v.replace(',','')) for v in line.split()]
        if not names:
            assert values[1:3]==[1630866,1610184]
            continue
        name=next(key for key in sorted(roster,key=len,reverse=True) if key and names.startswith(key))
        names=names[len(name):]
        assert roster[name] not in counts
        counts[roster[name]]=values[1:3]
    assert not names
assert len(counts)==72
receipt=here/'WI-2020.pdf.receipt.json';url=json.loads(receipt.read_text())['url']
rows=list(csv.DictReader((src/'county_returns.csv').open()))
for row in rows:
    row['pres2020_D'],row['pres2020_R']=counts[row['county']]
for field, expected in ctrl['certified_votes'].items():assert sum(int(row[field]) for row in rows)==expected
save(dest/'county_returns.csv',rows)
rows=list(csv.DictReader((src/ledger).open()))
for row in rows:
    if row['year']=='2020':
        row.update(method='post-recount canvass',source=url,count=counts[row['county']][{'D':0,'R':1}[row['party']]])
save(dest/ledger,rows)
for p in [here/'WI-2020.pdf',receipt]:link(p)
for n in ['county_returns.csv',ledger,'WI-2020.pdf',receipt.name]:ctrl['files'][n]=digest(dest/n)
ctrl['sources']['county_returns'].update(url=url,by_year={'2020':url,'2024':'https://doi.org/10.7910/DVN/VOQCHQ'})
(dest/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
