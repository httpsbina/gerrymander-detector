"""Build county controls from certified tables and preserve both reporting jurisdictions and geography."""
import csv,hashlib,json,os,re,sys
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
from workbook import sheets
here=Path(__file__).resolve().parent
r=here.parent
def save(path, rows):
    with path.open('w') as f:
        w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(rows)
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def norm(x):return re.sub(r'[^a-z]','',x.lower())
def prepare(state):
    src=r/'rdh-website'/state/'report-bundle'
    dest=here/'inputs'/state;dest.mkdir(parents=True,exist_ok=True)
    ctrl=json.loads((src/'controls.json').read_text())
    def link(f):
        p=dest/f.name
        if not p.exists():p.symlink_to(os.path.relpath(f,dest))
        return p.name
    for n in ctrl['files']:link(src/n)
    with (r.parent/'pilot-inputs/countypres_2000-2024.csv').open() as f:
        roster={norm(x['county_name']):x['county_fips'] for x in csv.DictReader(f) if x['year']=='2020' and x['state_po']==state and len(x['county_fips'])==5}
    controls=defaultdict(dict); cats=[];sources={}
    for year in [2020,2024]:
        parties=['pres'+str(year)+'_'+x for x in ('D','R')]
        if state=='ME':
            file=here/f'ME-{year}.xlsx'
            url=json.loads(Path(str(file)+'.receipt.json').read_text())['url']
            rows=next(sheets(file))[1]; c=[next(k for k,v in rows[2].items() if v==p) for p in ('Democratic','Republican')]
            totals={k[:3].upper():v for k,v in roster.items()};assert len(totals)==16
            parts=defaultdict(lambda:[0,0])
            for row in rows[3:]:
                code=row.get('A')
                if code in totals:
                    for i,col in enumerate(c):parts[code][i]+=int(row[col] or 0)
                elif row.get('B','').split(' ')[0] in totals and 'Total' in row['B']:
                    code=row['B'].split()[0];assert parts[code]==[int(row[x]) for x in c]
                    controls[totals[code]].update(zip(parties,parts[code]))
                elif row.get('B')=='STATE UOCAVA':
                    for field,col in zip(parties,c):cats.append(dict(field=field,certified=int(row[col]),in_block_source='included'))
            assert len(controls)==16
        else:
            file=here/f'MO-{year}-official-extract.csv'
            url=f'https://www.sos.mo.gov/CMSImages/ElectionResultsStatistics/ActualResults-November{3 if year==2020 else 5}{year}.pdf'
            receipt=Path(str(file)+'.receipt.json');receipt.write_text(json.dumps(dict(url=url,retrieved_utc=datetime.fromtimestamp(file.stat().st_mtime,timezone.utc).isoformat(),sha256=digest(file),representation='Numeric extract of official PDF pages 1–4; SHA-256 is for the extract'),indent=2)+'\n')
            with file.open() as f:rows=list(csv.DictReader(f))
            assert len(rows)==117 and len({row['jurisdiction'] for row in rows})==117
            for row in rows[:-1]:
                key=norm(row['jurisdiction']);key={'kansascity':'jackson','stlouis':'stlouiscounty'}.get(key,key)
                code=roster[key]
                for field,col in zip(parties,['Democratic','Trump']):
                    controls[code][field]=controls[code].get(field,0)+int(row[col])
            assert rows[-1]['jurisdiction']=='Total' and len(controls)==115
        for f in [file,Path(str(file)+'.receipt.json')]:ctrl['files'][link(f)]=digest(f)
        sources[str(year)]=url
        for field in parties:
            official=sum(row[field] for row in controls.values())+sum(cat['certified'] for cat in cats if cat['field']==field)
            assert official==ctrl['certified_votes'][field],(state,field,official,ctrl['certified_votes'][field])
    p=dest/'county_returns.csv';save(p,[dict(county=k,**v) for k,v in sorted(controls.items())]);ctrl['files'][p.name]=digest(p)
    ctrl['sources']['county_returns']=dict(file=p.name,url=sources['2020'],by_year=sources)
    if cats:
        p=dest/'statewide-only.csv';save(p,cats);ctrl['files'][p.name]=digest(p)
        ctrl['sources']['statewide_only']=dict(file=p.name,url=sources['2020'],by_year=sources)
    (dest/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
for state in sys.argv[1:]:prepare(state)
