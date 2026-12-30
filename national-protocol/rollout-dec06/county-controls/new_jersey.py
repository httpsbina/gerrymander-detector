"""Extract official New Jersey county rows from both PDFKit text extractions."""
import csv,hashlib,json,os,re
from pathlib import Path
from zipfile import ZipFile
here=Path(__file__).resolve().parent
r=here.parent
with ZipFile(r/'NJ/nj2020.pl.zip') as z,z.open('njgeo2020.pl') as f:
    codes={row[86].upper():row[9] for line in f if (row:=line.decode('latin1').split('|'))[2]=='050'}
assert len(codes)==21
src=r/'rdh-website/NJ/report-bundle'
out=here/'bundles/NJ';out.mkdir(parents=True,exist_ok=True)
ctl=json.loads((src/'controls.json').read_text())
for item in src.iterdir():
    if item.name!='controls.json' and not (out/item.name).exists():(out/item.name).symlink_to(os.path.relpath(item,out))
rows={code:{} for code in codes.values()}
for year in [2020,2024]:
    doc=(here/f'nj-{year}-extract.txt').read_text()
    for party,candidate in [('D','JOSEPH R. BIDEN' if year==2020 else 'KAMALA D. HARRIS'),('R','DONALD J. TRUMP')]:
        section=doc.split(candidate,1)[1].split('Total',1)[0]
        field=f'pres{year}_{party}'
        for name,code in codes.items():
            votes,=re.findall('^'+re.escape(name)+r'(?: DEMOCRATIC| REPUBLICAN)? ([\d,]+)$',section,re.M)
            rows[code][field]=int(votes.replace(',',''))
        assert sum(row[field] for row in rows.values())==ctl['certified_votes'][field],field
    pdf=here/f'nj-{year}.pdf'
    if not (out/pdf.name).exists():(out/pdf.name).symlink_to(os.path.relpath(pdf,out))
    ctl['files'][pdf.name]=hashlib.sha256(pdf.read_bytes()).hexdigest()
p=out/'county_returns.csv'
with p.open('w') as f:
    w=csv.DictWriter(f,fieldnames=['county',*sorted(ctl['certified_votes'])]);w.writeheader()
    for county,row in sorted(rows.items()):w.writerow(dict(county=county,**row))
ctl['files'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
ctl['sources']['county_returns']={'file':p.name,'url':'https://www.nj.gov/state/elections/assets/pdf/election-results/2024/2024-official-general-results-president.pdf','evidence':['nj-2020.pdf','nj-2024.pdf']}
(out/'controls.json').write_text(json.dumps(ctl,indent=2)+'\n')
