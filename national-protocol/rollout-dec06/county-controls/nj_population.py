"""Carry both PL94 residents and the NJ congressional population through the data gate."""
import datetime,io,json,os,re,xml.etree.ElementTree as ET,zipfile,hashlib
from pathlib import Path
import geopandas as gpd
import pandas as pd
here=Path(__file__).resolve().parent
src=here/'bundles/NJ';out=here/'adjusted-bundles/NJ';out.mkdir(parents=True,exist_ok=True)
archive=here/'nj-adjustments.zip';url='https://nj.gov/state/assets/2020-census-data/combined-2020-census-data.zip'
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
archive.with_suffix('.zip.receipt.json').write_text(json.dumps(dict(url=url,sha256=digest(archive),retrieved=datetime.datetime.fromtimestamp(archive.stat().st_mtime,datetime.timezone.utc).isoformat()),indent=2))
blocks={}
with zipfile.ZipFile(archive) as z:
    books=[f for f in z.namelist() if 'Reallocated' in f and '/blocks/' in f and f.endswith('.xlsx')]
    assert len(books)==21 and z.testzip() is None
    for book in books:
        with zipfile.ZipFile(io.BytesIO(z.read(book))) as wb:
            strings=[''.join(el.itertext()) for el in ET.fromstring(wb.read('xl/sharedStrings.xml'))]
            total=0;subtotal=None
            for _,row in ET.iterparse(wb.open('xl/worksheets/sheet1.xml')):
                if not row.tag.endswith('}row'):continue
                data={}
                for cell in row:
                    v=cell.find('{*}v')
                    if v is not None:data[re.sub(r'\d','',cell.get('r'))]=strings[int(v.text)] if cell.get('t')=='s' else v.text
                if data.get('I','').endswith('County') and 'A' not in data and 'L' in data:subtotal=int(data['L'])
                if data.get('A')=='34' and re.fullmatch(r'\d{4}',data.get('F','')):
                    key='34'+data['B'].zfill(3)+data['D'].zfill(6)+data['F']
                    assert key not in blocks
                    blocks[key]=int(data['L']);total+=blocks[key]
                row.clear()
            assert total==subtotal,(book,total,subtotal)
ctl=json.loads((src/'controls.json').read_text())
for name in ctl['files']:
    if name in ['units.gpkg','points.gpkg']:continue
    if not (out/name).exists():(out/name).symlink_to(os.path.relpath(src/name,out))
pts=gpd.read_file(src/'points.gpkg');units=gpd.read_file(src/'units.gpkg')
assert set(pts.point_id)==set(blocks) and pts.point_id.is_unique
pts['population']=pts.point_id.map(blocks);byunit=pts.groupby('unit_id').population.sum()
units['population']=units.unit_id.map(byunit)
assert units.population.notna().all() and sum(blocks.values())==units.population.sum()
for name,frame in [('points',pts),('units',units)]:
    target=out/(name+'.gpkg');frame.to_file(target,layer=name,driver='GPKG');ctl['files'][target.name]=digest(target)
csv=out/'adjusted_population.csv';units[['unit_id','population']].rename(columns={'population':'adjusted_population'}).to_csv(csv,index=False)
ctl['files'][csv.name]=digest(csv);ctl['population_basis']='official_prison_adjusted';ctl['congressional_population_total']=int(units.population.sum())
ctl['sources']['adjusted_population']={'url':url,'file':csv.name,'archive_sha256':digest(archive)}
(out/'controls.json').write_text(json.dumps(ctl,indent=2)+'\n')
print(len(blocks),len(units),ctl['pl94_resident_total'],ctl['congressional_population_total'])
