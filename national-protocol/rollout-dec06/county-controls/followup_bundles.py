"""Stage NJ's two population bases and Kentucky's certified county returns separately."""
from pathlib import Path
import csv, hashlib, json, os, datetime, zipfile
p = Path(__file__).resolve().parent
def pin(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path, obj): path.write_text(json.dumps(obj,indent=2)+'\n')
for state in ('KY','NJ'):
    src=(p/('adjusted-bundles' if state=='NJ' else 'bundles')/state)
    target=p/'followup-bundles'/state
    target.mkdir(exist_ok=True,parents=True)
    ctl=json.loads((src/'controls.json').read_text())
    if state=='KY':
        with zipfile.ZipFile(p.parent/'KY/ky2020.pl.zip') as z:

            fips={a[86].lower().replace(' county',''):a[9] for line in z.read('kygeo2020.pl').decode('latin1').splitlines() if (a:=line.split('|'))[2]=='050'}
        values={}
        for year,doc in [(2020,'2020%20General%20Election%20Results.pdf'),(2024,'2024%20General%20Election%20Certification%20as%20Amended%20on%20December%209th%202024.pdf')]:
            table=p/f'KY-{year}-certified.csv'
            url='https://elect.ky.gov/results/2020-2029/Documents/'+doc
            receipt=table.with_suffix('.csv.receipt.json')
            if not receipt.exists():dump(receipt,dict(url=url,retrieved=datetime.datetime.fromtimestamp(table.stat().st_mtime,datetime.timezone.utc).isoformat(),sha256=pin(table),method='Official PDF presidential tables via web reader; hash identifies county transcription'))
            for path in (table,receipt):
                ctl['files'][path.name]=pin(path)
                dest=target/path.name
                if not dest.exists():dest.symlink_to(os.path.relpath(path,target))
            rows=list(csv.DictReader(table.open()))
            assert len(rows)==len({r['name'] for r in rows})==120
            for row in rows:
                code=fips[row['name'].lower()]
                for party in ('D','R'):values.setdefault(code,{})[f'pres{year}_{party}']=int(row[party])
        file=target/'county_returns.csv'
        with file.open('w') as f:
            w=csv.DictWriter(f,fieldnames=['county',*sorted(next(iter(values.values())))]);w.writeheader()
            for code,v in sorted(values.items()):w.writerow(dict(county=code,**v))
        ctl['files'][file.name]=pin(file)
        ctl['sources']['county_returns']=dict(url='https://elect.ky.gov/results/2020-2029/',file=file.name,tables=['KY-2020-certified.csv','KY-2024-certified.csv'])
        for name in list(ctl['files']):
            if name in ('ky-2020-official-extract.csv','countypres_2000-2024.csv','KY-county-sources.csv'):del ctl['files'][name]
    for name in ctl['files']:
        dest=target/name
        origin=p/'bundles/NJ/points.gpkg' if state=='NJ' and name=='points.gpkg' else src/name
        if not dest.exists():dest.symlink_to(os.path.relpath(origin,target))
        ctl['files'][name]=pin(dest)
    dump(target/'controls.json',ctl)
