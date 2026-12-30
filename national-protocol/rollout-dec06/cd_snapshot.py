"""Partition Census CD119 block equivalency, validating membership and coverage."""
import gzip,json,zipfile,hashlib
import pandas as pd
from acquire import ROOT
import re
statefolders={re.search(r'ST(\d+)',next(p.glob('BlockAssign_ST*.zip')).name)[1]:p for p in ROOT.iterdir() if p.is_dir() and len(p.name)==2}
assert len(statefolders)==44
with zipfile.ZipFile(ROOT/'cd119.zip') as z,z.open('NationalCD119.txt') as f:
    handles={}
    try:
        assert f.readline().strip()==b'GEOID,CDFP'
        for line in f:
            code=line[:2].decode('ascii')
            if code not in statefolders:continue
            if code not in handles:
                handles[code]=gzip.open(statefolders[code]/'cd119-blocks.csv.gz','wb')
                handles[code].write(b'block,cd119\n')
            handles[code].write(line)
    finally:
        for h in handles.values():h.close()
for folder in statefolders.values():
    plan=pd.read_csv(folder/'cd119-blocks.csv.gz',dtype=str).set_index('block',verify_integrity=True)
    roster=pd.read_csv(folder/'residents.csv.gz',usecols=['block'],dtype=str).set_index('block',verify_integrity=True)
    report=dict(blocks=len(plan),missing=len(roster.index.difference(plan.index)),extra=len(plan.index.difference(roster.index)),district_labels=sorted(plan.cd119.unique()),source=json.loads((ROOT/'cd119.zip.receipt.json').read_text()))
    (folder/'cd119-coverage.json').write_text(json.dumps(report,indent=2))
    print(folder.name,report['missing'],report['extra'],flush=True)
