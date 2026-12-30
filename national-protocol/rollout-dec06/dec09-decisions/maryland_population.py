"""Stage Maryland's official block balance counts and retain resident scoring weights."""
import csv, gzip, hashlib, io, json, os, zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import geopandas as gpd
import xml.etree.ElementTree as ET

here=Path(__file__).resolve().parent
src=here.parent/'shift-dec08-09/combined-reports/MD'
out=here/'production-inputs/MD'
out.mkdir(exist_ok=True,parents=True)
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def dump(p,d):p.write_text(json.dumps(d,indent=2)+'\n')
base='https://mgaleg.maryland.gov/Other/Redistricting/adjusted%20data/'
for local,remote in [('MD-legislature-data-index.pdf','data_download.pdf'),('MD-Adjusted2020Blockcsv.zip','Adjusted2020Blockcsv.zip'),('MD-Adjusted2020Blockxlsx.zip','Adjusted2020Blockxlsx.zip')]:
    path=here/local
    dump(here/(local+'.receipt.json'),dict(url=base+remote,sha256=sha(path),retrieved=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()))
with gzip.open(src/'block_units.csv.gz','rt') as f:
    mapping={r['block']:r['unit_id'] for r in csv.DictReader(f)}
expected=len(mapping)
archive=here/'MD-Adjusted2020Blockxlsx.zip'
counts=Counter()
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    with zipfile.ZipFile(io.BytesIO(z.read('Blocks.xlsx'))) as book:
        strings=[''.join(el.itertext()) for el in ET.fromstring(book.read('xl/sharedStrings.xml'))]
        for _,row in ET.iterparse(book.open('xl/worksheets/sheet1.xml')):
            if not row.tag.endswith('}row'):continue
            values={c.get('r').rstrip('0123456789'):c.findtext('{*}v') for c in row}
            if row.get('r')=='1':
                assert strings[int(values['A'])]=='Block' and strings[int(values['G'])]=='Adj_Population'
            else:
                block=values['A']
                assert len(block)==15 and block.isdecimal()
                counts[mapping.pop(block)]+=int(values['G'])
            row.clear()
assert not mapping and sum(counts.values())==6175403
ctl=json.loads((src/'controls.json').read_text())
for name in ctl['files']:
    assert sha(src/name)==ctl['files'][name]
    if name!='units.gpkg' and not (out/name).exists():(out/name).symlink_to(os.path.relpath(src/name,out))
u=gpd.read_file(src/'units.gpkg',layer='units')
assert set(counts)==set(u.unit_id) and u.population.equals(u.pl94_population)
u['population']=u.unit_id.map(counts)
assert min(u.population)>=0 and u.pl94_population.sum()==6177224
u.to_file(out/'units.gpkg',layer='units',driver='GPKG')
readback=gpd.read_file(out/'units.gpkg',layer='units')
assert u.geometry.to_wkb().equals(readback.geometry.to_wkb()) and u.population.equals(readback.population)
u[['unit_id','population']].rename(columns={'population':'adjusted_population'}).to_csv(out/'adjusted_population.csv',index=False)
ctl.update(population_basis='official_prison_adjusted',congressional_population_total=sum(counts.values()))
ctl['sources']['adjusted_population']=dict(url=base+'Adjusted2020Blockxlsx.zip',file='adjusted_population.csv',archive_sha256=sha(archive))
for name in ['adjusted_population.csv','units.gpkg']:ctl['files'][name]=sha(out/name)
dump(out/'controls.json',ctl)
print(expected,'unique blocks;',len(counts),'units;',sum(counts.values()),'adjusted population')
