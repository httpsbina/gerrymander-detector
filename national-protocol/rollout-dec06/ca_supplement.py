"""Replay California electoral gates using the certified amended county canvass."""
import json
import os
import re
import sys
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

import pandas as pd

R = Path(__file__).resolve().parent
P = R/'CA'
ORIGINAL = P/'electoral-104/bundle'
OUT = P/'overnight-electoral'
sys.path.insert(0,str(R/'surcharge-selection/release-src'))
from protocol import digest, raw_blocks, validate_roster, county_calibration
from gate_checks import inspect


def run():
    OUT.mkdir(exist_ok=True)
    table = pd.read_csv(P/'county-canvasses.csv',dtype={'county':str}).set_index('name',verify_integrity=True)
    fields = ['pres2020_D','pres2020_R']
    pdf=P/'ssov-2020-county.pdf'
    assert digest(pdf)==json.loads(Path(str(pdf)+'.receipt.json').read_text())['sha256']
    with TemporaryDirectory() as module_cache:
        text=subprocess.check_output(['/usr/bin/swift','-module-cache-path',module_cache,
                                      str(R/'pdf_text_macos.swift'),str(pdf)],text=True)
    (P/'ssov-2020-county.txt').write_text(text)
    records = {}
    for name in table.index:
        match, = re.findall('^'+re.escape(name)+r'(?:1)? ([\d,]+) ([\d,]+) [\d,]+ ',text,re.M)
        records[name] = [int(x.replace(',','')) for x in match]
    changed = pd.DataFrame.from_dict(records,orient='index',columns=fields).reindex(table.index)
    delta = changed-table[fields]
    nonzero = delta.loc[delta.ne(0).any(axis=1)].copy()
    assert len(table)==58 and nonzero.index.tolist()==['Butte']
    assert nonzero.loc['Butte'].tolist()==[389,89]
    table[fields] = changed
    returns = table.set_index('county')
    official = json.loads((P/'fec.json').read_text())['certified_votes']
    assert returns.sum().to_dict()==official
    returns.to_csv(OUT/'county_returns.csv')
    ctrl = json.loads((ORIGINAL/'controls.json').read_text())
    for name,pin in ctrl['files'].items():
        if name=='county_returns.csv':continue
        if digest(ORIGINAL/name)!=pin:raise ValueError(name)
        if not (OUT/name).exists():os.link(ORIGINAL/name,OUT/name)
    for name in ['ssov-2020-county.pdf','ssov-2020-complete.pdf']:
        if not (OUT/name).exists():os.link(P/name,OUT/name)
        assert digest(OUT/name)==json.loads((P/(name+'.receipt.json')).read_text())['sha256']
    def source(name):
        return dict(file=name,url=json.loads((P/(name+'.receipt.json')).read_text())['url'])
    amendment = source('ssov-2020-complete.pdf')
    county_table = source('ssov-2020-county.pdf')
    ctrl['sources'].update(pres2020=county_table,amendment=amendment,
                           documented_corrections=dict(file='documented_corrections.csv',url=amendment['url']),
                           county_returns=dict(file='county_returns.csv',url=county_table['url']))
    pd.DataFrame([dict(county='06007',contest='pres2020',kind='county_only',D=389,R=89,evidence='amendment')]).to_csv(OUT/'documented_corrections.csv',index=False)
    ctrl['certified_votes']=official
    for name in ['ssov-2020-county.pdf','ssov-2020-complete.pdf','documented_corrections.csv','county_returns.csv']:
        ctrl['files'][name]=digest(OUT/name)
    (OUT/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
    blocks = raw_blocks(ctrl,OUT)
    validate_roster(ctrl,OUT,blocks)
    adjusted, ledger = county_calibration(ctrl,OUT,blocks)
    for f in returns:
        delta = (adjusted[f].groupby(blocks.county).sum()-returns[f]).abs()
        assert len(delta)==58 and delta.max()<=1e-6
    checks=inspect(json.loads((R.parent/'states/CA.json').read_text()),OUT)
    assert checks['county_votes']['status']=='pass' and checks['block_population']['status']=='pass'
    report=dict(source=county_table,documentation=amendment,amendment_date='2020-12-18',
                changed_counties=nonzero.to_dict('index'),county_candidates=len(returns)*len(returns.columns),
                fec=official,county_sums=returns.sum().to_dict(),documented_placement=ledger['documented_placement'],flags=ledger['flags'],
                roster=len(blocks),checks=checks)
    pd.DataFrame(ledger['factors']).to_csv(OUT/'calibration-factors.csv',index=False)
    (OUT/'result.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['changed_counties'],report['county_candidates'],report['flags'])

if __name__=='__main__':run()
