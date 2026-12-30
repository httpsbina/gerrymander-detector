"""Build Washington controls from the Secretary of State's county breakdowns."""
import csv, hashlib, json, os, re
from pathlib import Path
from zipfile import ZipFile

here=Path(__file__).resolve().parent
r=here.parent
out=here/'bundles/WA'
out.mkdir(parents=True,exist_ok=True)
with ZipFile(r/'WA/wa2020.pl.zip') as z, z.open('wageo2020.pl') as f:
    names={}
    for line in f:
        row=line.decode('latin1').split('|')
        if row[2]=='050':names[row[86]]=row[9]
assert len(names)==39
fec=json.loads((r/'WA/fec.json').read_text())['certified_votes']
controls={code:{} for code in names.values()}
src=r/'rdh-website/WA/report-bundle'
ctl=json.loads((src/'controls.json').read_text())
for p in src.iterdir():
    if p.name!='controls.json' and not (out/p.name).exists():(out/p.name).symlink_to(os.path.relpath(p,out))
for date in ['20201103','20241105']:
    year=date[:4]
    p=here/f'wa-{date}.html'
    s=p.read_text()
    for name,rows in re.findall(r'<td class="CountyName"[^>]*>([^<]+)</td>(.*?)(?=<td class="CountyName"|</table>)',s,re.S):
        for party,candidate in [('D','Joseph R. Biden' if year=='2020' else 'Kamala D. Harris'),('R','Donald J. Trump')]:
            count,=re.findall(r'<div class="CandidateName">'+re.escape(candidate)+r' /[^<]*</div>[^\n]*?</td><td class="CandidateVotes">([\d,]+)</td>',rows)
            controls[names[name]][f'pres{year}_{party}']=int(count.replace(',',''))
    if not (out/p.name).exists():(out/p.name).symlink_to(os.path.relpath(p,out))
    ctl['files'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
for key in fec:assert sum(row[key] for row in controls.values())==fec[key],key
p=out/'county_returns.csv'
with p.open('w') as f:
    w=csv.DictWriter(f,fieldnames=['county',*sorted(fec)]);w.writeheader()
    for county,row in sorted(controls.items()):w.writerow(dict(county=county,**row))
ctl['files'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
ctl['sources']['county_returns']={'file':p.name,'url':'https://results.vote.wa.gov/results/20241105/president-vice-president_bycounty.html','evidence':['wa-20201103.html','wa-20241105.html']}
(out/'controls.json').write_text(json.dumps(ctl,indent=2)+'\n')
