"""Stage California's two certified presidential county canvasses."""
from acquire import ROOT, fetch
import html,re
for year,slug in [(2020,'november-3-2020'),(2024,'nov-5-2024')]:
    url='https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/general-election-'+slug+'/statement-vote'
    name=f'CA/sov-{year}.html'
    fetch((name,url))
    doc=(ROOT/name).read_text()
    line=re.search(r'President by County.{0,1800}?href="([^"]+\.xlsx)"',doc,re.I|re.S)
    if not line:raise ValueError('Missing county workbook')
    fetch((f'CA/canvass-{year}.xlsx',html.unescape(line[1])))
import json,sys,pandas as pd,hashlib
sys.path.insert(0,str(ROOT.parent))
from pilot_votes import workbook
from protocol import digest
data=ROOT.parent/'pilot-data/CA'
control=json.loads((data/'controls.json').read_text())
county=pd.read_csv(ROOT.parent/'pilot-inputs/controls/county2020.txt',sep='|',encoding='latin1',dtype=str)
county=county[county.STATE=='CA'].copy()
county['name']=county.COUNTYNAME.str.removesuffix(' County')
county['county']=county.STATEFP+county.COUNTYFP
table=county.set_index('name')[['county']]
fec=json.loads((ROOT/'CA/fec.json').read_text())['certified_votes']
gaps={}
for year in [2020,2024]:
    rows=workbook(ROOT/'CA'/f'canvass-{year}.xlsx',1)
    assert rows[1]['B']=='DEM' and rows[1]['C']=='REP'
    matches=[r for r in rows if r.get('A') in table.index]
    assert len(matches)==len({r['A'] for r in matches})==58
    for col,party in [('B','D'),('C','R')]:
        k=f'pres{year}_{party}'
        table[k]=pd.Series({r['A']:int(r[col]) for r in matches})
        total=int(table[k].sum())
        assert total==int(next(r[col] for r in rows if r.get('A')=='State Totals'))
        gaps[k]=total-fec[k]
        control['certified_votes'][k]=total
table.to_csv(ROOT/'CA/county-canvasses.csv')
file=data/'county_returns.csv'
table.set_index('county').to_csv(file)
(ROOT/'CA/canvass-minus-fec.json').write_text(json.dumps(gaps,indent=2))
control['files'][file.name]=digest(file)
for y in [2020,2024]:
    evidence=f'canvass-{y}.xlsx'
    import shutil
    shutil.copyfile(ROOT/'CA'/evidence,data/evidence)
    control['files'][evidence]=digest(data/evidence)
    control['sources'][f'pres{y}']={'url':json.loads((ROOT/'CA'/(evidence+'.receipt.json')).read_text())['url'],'file':evidence}
control['sources']['county_returns']={'url':json.loads((ROOT/'CA/canvass-2024.xlsx.receipt.json').read_text())['url'],'file':file.name}
(data/'controls.json').write_text(json.dumps(control,indent=2))
print(gaps)
