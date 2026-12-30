"""Stage the geographically reconciled Hawaii certified controls for the sealed gate."""
import csv,hashlib,json,os
from pathlib import Path
s=Path(__file__).resolve().parent
bundle=s/'production-inputs/HI'
bundle.mkdir(exist_ok=True,parents=True)
base=s.parent/'rdh-website/HI/report-bundle'
ctrl=json.loads((base/'controls.json').read_text())
def pin(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def link(p):
 target=bundle/p.name
 if not target.exists():target.symlink_to(os.path.relpath(p.resolve(),bundle))
 assert pin(p)==pin(target)
for name,h in ctrl['files'].items():
 p=base/name; assert pin(p)==h;link(p)
counts={}
for year in [2020,2024]:
 screen=s/f'HI-{year}-county-screen.csv'
 for r in csv.DictReader(screen.open()):
  assert r['material']=='False'
  county=r['county'];key=f"pres{year}_{r['party']}";counts.setdefault(county,{})[key]=int(r['control'])
 for key in ['D','R']:
  k=f'pres{year}_{key}';assert sum(row[k] for row in counts.values())==ctrl['certified_votes'][k]
assert len(counts)==5
p=bundle/'county_returns.csv'
with p.open('w') as f:
 w=csv.DictWriter(f,fieldnames=['county','pres2020_D','pres2020_R','pres2024_D','pres2024_R']);w.writeheader();w.writerows(dict(county=k,**v) for k,v in sorted(counts.items()))
ctrl['files'][p.name]=pin(p)
ctrl['sources']['county_returns']=dict(file=p.name,url='https://elections.hawaii.gov/election-results/')
for p in sorted(s.glob('HI-*.receipt.json')):
 obj=json.loads(p.read_text());src=p.with_name(p.name.removesuffix('.receipt.json'));assert pin(src)==obj['sha256']
 for path in (p,src):link(path);ctrl['files'][path.name]=pin(path)
for p in [s/'HI-2020-county-screen.csv',s/'HI-2024-county-screen.csv',s/'HI-2020-precinct-spatial-check.json',s/'HI-four-certified-reporting-counties.json']:
 link(p);ctrl['files'][p.name]=pin(p)
(bundle/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
