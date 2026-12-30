"""Pin Huron's actual statistical-adjustment row to the combined report bundle."""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

here = Path(__file__).resolve().parent
original = here.parent/'shift-dec08-09/combined-reports/MI'
out = here/'production-inputs/MI'
out.mkdir(parents=True, exist_ok=True)
manifest = json.loads((original/'controls.json').read_text())
for name in manifest['files']:
    dest = out/name
    if not dest.exists():
        dest.symlink_to(os.path.relpath(original/name,out))
archive = here/'mi_2024_gen_prec_csv.zip'
receipt = json.loads(archive.with_suffix('.zip.receipt.json').read_text())
assert hashlib.sha256(archive.read_bytes()).hexdigest() == receipt['sha256']
with zipfile.ZipFile(archive) as z:
    rows = [r for r in csv.DictReader(io.TextIOWrapper(z.open('mi_2024_gen_prec.csv'))) if r['GEOID']=='26063']
fields = ('G24PREDHAR','G24PRERTRU')
assert [sum(int(r[k]) for r in rows) for k in fields] == [5522,13224]
adj, = [r for r in rows if 'Statistical Adjustments' in r['UNIQUE_ID']]
assert [int(adj[k]) for k in fields] == [80,286]
name='huron-correction.csv'
with (out/name).open('w') as f:
    w=csv.writer(f);w.writerow(['county','contest','kind','D','R','evidence'])
    w.writerow(['26063','pres2024','county_only',adj[fields[0]],adj[fields[1]],'huron_precinct_export'])
if not (out/archive.name).exists():
    (out/archive.name).symlink_to(os.path.relpath(archive,out))
for key,file in [('huron_precinct_export',archive.name),('documented_corrections',name)]:
    manifest['files'][file]=hashlib.sha256((out/file).read_bytes()).hexdigest()
    manifest['sources'][key]=dict(url=receipt['url'],file=file)
(out/'controls.json').write_text(json.dumps(manifest,indent=2)+'\n')
