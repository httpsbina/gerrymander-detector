"""Check G24 block registration against the Secretary of State's 15-day control."""
from pathlib import Path
import hashlib
import json
import pandas as pd

folder = Path(__file__).resolve().parent / 'CA'
sources = {}
for name in ('registration-15day-2024.pdf', 'state_g24_registration_by_block20.zip'):
    receipt = json.loads((folder/(name+'.receipt.json')).read_text())
    with (folder/name).open('rb') as stream:
        assert hashlib.file_digest(stream,'sha256').hexdigest()==receipt['sha256']
    sources[name]=receipt
blocks = pd.read_csv(folder/'state_g24_registration_by_block20.zip',
                     usecols=['BLOCK20','TOTREG_R'],dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True)
counts = blocks.TOTREG_R
assert counts.notna().all() and counts.ge(0).all() and counts.dtype.kind in 'iu'
# October 21 row, Registered Voters column, historical statistics table on page 1.
control = 22595659
result = dict(rows=len(blocks),zero_rows=int(counts.eq(0).sum()),minimum=int(counts.min()),
              statewide_sum=int(counts.sum()),official_total=control,difference=int(counts.sum()-control),
              qualifies_for_merge=bool(counts.gt(0).all() and counts.sum()==control),sources=sources)
(folder/'swd-2024-statewide-registration-control.json').write_text(json.dumps(result,indent=2)+'\n')
