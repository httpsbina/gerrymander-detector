"""Build Maryland controls from the Secretary of State's county breakdowns."""
import csv, hashlib, json, os, re
from pathlib import Path
from zipfile import ZipFile

here=Path(__file__).resolve().parent
r=here.parent
out=here/'bundles/MD'
out.mkdir(parents=True,exist_ok=True)
with ZipFile(r/'MD/md2020.pl.zip') as z, z.open('mdgeo2020.pl') as f:
    names={}
    for line in f:
        row=line.decode('latin1').split('|')
        if row[2]=='050':names['Baltimore City' if row[9]=='24510' else row[86]]=row[9]
assert len(names)==24
fec=json.loads((r/'MD/fec.json').read_text())['certified_votes']
controls={code:{} for code in names.values()}
src=r/'rdh-website/MD/report-bundle'
ctl=json.loads((src/'controls.json').read_text())
for p in src.iterdir():
    if p.name!='controls.json' and not (out/p.name).exists():(out/p.name).symlink_to(os.path.relpath(p,out))
for year in ('2020','2024'):
    p=here/f'md-{year}-results.html'
    tables=re.findall(r'<table\b.*?</table>',p.read_text(),re.S|re.I)
    table,=[t for t in tables if 'Donald J. Trump' in t and 'Allegany' in t]
    rows=[[' '.join(re.sub('<[^>]*>',' ',cell).split()) for cell in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>',row,re.S|re.I)]
          for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',table,re.S|re.I)]
    columns={party:next(i for i,key in enumerate(rows[0]) if key.startswith(name))
             for party,name in [('D','Joe Biden' if year=='2020' else 'Kamala D. Harris'),('R','Donald J. Trump')]}
    for row in rows[1:]:
        name=row[0].replace('Saint ', 'St. ').replace('Baltimore County','Baltimore').replace('&#39;',"'")
        if name not in names:continue
        for party,i in columns.items():
            key=f'pres{year}_{party}'
            assert key not in controls[names[name]]
            controls[names[name]][key]=int(row[i].replace(',',''))
    if not (out/p.name).exists():(out/p.name).symlink_to(os.path.relpath(p,out))
    ctl['files'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
ctl['certified_votes']=fec
fec_path=r/'MD/fec.json'
if not (out/'fec.json').exists():(out/'fec.json').symlink_to(os.path.relpath(fec_path,out))
ctl['files']['fec.json']=hashlib.sha256(fec_path.read_bytes()).hexdigest()
for year,ref in zip(('2020','2024'),json.loads(fec_path.read_text())['inputs']):
    ctl['sources']['pres'+year]={'file':'fec.json','url':ref['url']}
for key in fec:assert sum(row[key] for row in controls.values())==fec[key],key
p=out/'county_returns.csv'
with p.open('w') as f:
    w=csv.DictWriter(f,fieldnames=['county',*sorted(fec)]);w.writeheader()
    for county,row in sorted(controls.items()):w.writerow(dict(county=county,**row))
ctl['files'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
ctl['sources']['county_returns']={'file':p.name,'url':'https://www.elections.maryland.gov/elections/archive/2024/General_Results/gen_detail_results_2024_1_1.html','evidence':['md-2020-results.html','md-2024-results.html']}
(out/'controls.json').write_text(json.dumps(ctl,indent=2)+'\n')
