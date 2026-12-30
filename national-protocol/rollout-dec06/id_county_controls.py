"""Reconcile the two Idaho county exports to their statewide rows and to FEC."""
import csv
import json
from pathlib import Path
from zipfile import ZipFile
R=Path(__file__).resolve().parent/'ID'
with ZipFile(R/'id2020.pl.zip') as archive,archive.open('idgeo2020.pl') as f:
    names={}
    for line in f:
        row=line.decode('latin1').split('|')
        if row[2]=='050':names[row[86]]=row[9]
assert len(names)==44
fec=json.loads((R/'fec.json').read_text())['certified_votes']
county={code:{} for code in names.values()}
totals={}
for year in (2020,2024):
    with (R/f'county-control-{year}.csv').open() as f:rows=list(csv.DictReader(f))
    for candidate,party in [('Trump','R'),('Biden' if year==2020 else 'Harris','D')]:
        key,=[c for c in rows[0] if candidate in c]
        field=f'pres{year}_{party}'
        total,={int(r[key].replace(',','')) for r in rows if r['County']=='Totals'}
        actual={r['County']:int(r[key].replace(',','')) for r in rows if r['County']!='Totals'}
        assert set(actual)==set(names) and sum(r['County']!='Totals' for r in rows)==44
        assert sum(actual.values())==total
        totals[field]=dict(county_sum=total,fec=fec[field],difference=total-fec[field])
        for name,value in actual.items():county[names[name]][field]=value
with (R/'overnight-candidate-county-controls.csv').open('w') as f:
    writer=csv.DictWriter(f,fieldnames=['county',*sorted(fec)])
    writer.writeheader()
    writer.writerows(dict(county=code,**row) for code,row in sorted(county.items()))
(R/'overnight-county-control-screen.json').write_text(json.dumps(dict(counties=44,totals=totals,
 status='numeric reconciliation only; require documented certification before admission',
 sources={p.name:json.loads(p.read_text()) for p in R.glob('*.receipt.json') if p.name.startswith(('county-control','id2020.pl','official-2024','canvass-'))}),indent=2)+'\n')
print(totals)
