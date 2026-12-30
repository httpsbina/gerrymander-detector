"""Reconcile two authorized county reporting differences from the original block votes."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

R = Path(__file__).resolve().parent
N = R.parent
sys.path.insert(0, str(N))
from pilot_review import FIELDS
from vote_reconciliation import write_adjustments


def documented(blocks, folder):
    report = json.loads((N/'pilot-inputs/NC/county_review.json').read_text())['source']
    certified = pd.read_csv(folder/'county_canvass.csv', dtype={'county': str}).set_index('county')
    controls = N/'pilot-inputs/controls'
    unsorted = pd.read_csv(controls/'results_pct_20241105.zip', sep='\t', encoding='latin1', low_memory=False)
    presidential = unsorted[unsorted['Contest Name'].str.contains('PRESIDENT')]
    after = blocks[FIELDS].astype(float).copy()
    records = []
    for county, code in [('BLADEN', '37017'), ('HALIFAX', '37083')]:
        mask = blocks.county.eq(code)
        for party, field in zip(('DEM','REP'), FIELDS[2:]):
            raw = blocks.loc[mask, field]
            sorted_total = report[county]['sorted_total'][party]
            omitted = report[county]['sorted_codes_absent_from_blocks'][party]
            local = presidential[presidential.County.eq(county) & presidential['Choice Party'].eq(party)]
            unsorted_total = int(local['Total Votes'].sum())
            if unsorted_total != certified.loc[code,field] or not np.isclose(raw.sum()+omitted, sorted_total, atol=1e-6, rtol=0):
                raise ValueError(f'{county} {field} reporting decomposition failed')
            correction = unsorted_total - sorted_total
            after.loc[mask,field] = raw + (omitted+correction)*raw/raw.sum()
            if not np.isclose(after.loc[mask,field].sum(), unsorted_total, atol=1e-6, rtol=0):
                raise ValueError(f'{county} {field} post-allocation mismatch')
            records.append(dict(county=county,field=field,raw=float(raw.sum()),missing_codes=omitted,
                                sorted=sorted_total,unsorted_minus_sorted=correction,unsorted=unsorted_total,
                                certified=int(certified.loc[code,field]),net=omitted+correction))
    pd.DataFrame(records).to_csv(folder/'county-only-components.csv',index=False)
    write_adjustments(folder/'documented-county-only.csv.gz',blocks,after)
    return after
