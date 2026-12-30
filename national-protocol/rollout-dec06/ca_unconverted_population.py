"""Join the frozen conversion omissions to PL P5 and G24 block registration."""
import csv
import json
import hashlib
from pathlib import Path
from zipfile import ZipFile
import pandas as pd

folder = Path(__file__).resolve().parent/'CA'
names = ['ca2020.pl.zip','state_g24_sr_blk_map.csv','state_g24_registration_by_block20.zip']
receipts = {}
for name in names:
    receipt = json.loads((folder/(name+'.receipt.json')).read_text())
    with (folder/name).open('rb') as handle:
        assert hashlib.file_digest(handle, 'sha256').hexdigest()==receipt['sha256']
    receipts[name]=receipt
converted = set(pd.read_csv(folder/names[1],usecols=['BLOCK_KEY'],dtype=str).BLOCK_KEY)
records = []
with ZipFile(folder/names[0]) as z, z.open('cageo2020.pl') as geo, z.open('ca000032020.pl') as p5:
    for geography, group in zip(geo,p5,strict=True):
        g = geography.rstrip().split(b'|')
        p = group.rstrip().split(b'|')
        assert g[7]==p[4]
        if g[2]!=b'750' or int(g[90])==0 or g[9].decode() in converted:
            continue
        population, gq = int(g[90]), int(p[5])
        assert gq == int(p[6])+int(p[11]) and 0<=gq<=population
        records.append((g[9].decode(),population,gq))
blocks = pd.DataFrame(records,columns=['block','population','group_quarters']).set_index('block',verify_integrity=True)
assert len(blocks)==8628 and blocks.population.sum()==373492
registration = pd.read_csv(folder/names[2],usecols=['BLOCK20','TOTREG_R'],dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True)
assert registration.TOTREG_R.notna().all() and registration.TOTREG_R.ge(0).all()
blocks['registered'] = registration.TOTREG_R.reindex(blocks.index).astype('Int64')
blocks.to_csv(folder/'swd-2024-unconverted-registration.csv.gz',compression={'method':'gzip','mtime':0})
counts = dict(blocks=len(blocks), population=int(blocks.population.sum()), group_quarters=int(blocks.group_quarters.sum()),
              positive=int(blocks.registered.gt(0).sum()), explicit_zero=int(blocks.registered.eq(0).sum()),
              absent=int(blocks.registered.isna().sum()),registered=int(blocks.registered.sum()))
print(counts)
(folder/'swd-2024-unconverted-registration.json').write_text(json.dumps(dict(**counts, sources=receipts),indent=2)+'\n')
