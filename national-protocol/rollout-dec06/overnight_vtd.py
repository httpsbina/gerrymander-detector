"""Report residents in Census unassigned VTD rows and in unlisted blocks."""
import json
from pathlib import Path
import zipfile
import pandas as pd

ROOT=Path(__file__).resolve().parent
for p in sorted(ROOT.glob('??/baf-screen.json')):
    folder=p.parent
    meta=json.loads(p.read_text())
    residents=pd.read_csv(folder/'residents.csv.gz',usecols=['block','population'],dtype={'block':str}).set_index('block',verify_integrity=True)
    members=meta['member']
    codes=pd.Series(index=residents.index,dtype=str)
    if members:
        with zipfile.ZipFile(next(folder.glob('BlockAssign*.zip'))) as z:
            data=pd.read_csv(z.open(members[0]),sep='|',dtype=str).set_index('BLOCKID',verify_integrity=True)
        codes=data.DISTRICT.reindex(residents.index)
    report={}
    for key, take in [('unlisted',codes.isna()),('ZZZZZZ',codes.eq('ZZZZZZ')),('999999',codes.eq('999999'))]:
        pop=residents[take].population
        report[key]=dict(blocks=len(pop),residents=int(pop.sum()),populated_blocks=int((pop>0).sum()),counties=int(pop.index.str[:5].nunique()))
    (folder/'overnight-vtd-coverage.json').write_text(json.dumps(report,indent=2)+'\n')
    if report['ZZZZZZ']['blocks']:print(folder.name,report['ZZZZZZ'],flush=True)
