import re, sys,json
from pathlib import Path
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pilot_review import FIELDS,RAW,CONTROL,official
from vote_reconciliation import reconcile
from protocol import P
root=Path(__file__).resolve().parent/'NC'
counties=pd.read_csv(CONTROL/'county2020.txt',sep='|',dtype=str,encoding='latin1').query("STATE=='NC'")
ids=dict(zip(counties.COUNTYNAME.str.removesuffix(' County').str.upper(),counties.STATEFP+counties.COUNTYFP))
columns={}
for year,cols in [(2020,FIELDS[:2]),(2024,FIELDS[2:])]:
    rows={};county=None
    for line in (root/f'county{year}.pdf.layout').read_text().splitlines():
        start=re.match(r'^([A-Z ]+?)\s{2,}US PRESIDENT\s',line)
        if start: county=ids[start[1].strip()];rows.setdefault(county,{})
        m=re.search(r'(Joseph R\. Biden|Kamala D\. Harris|Donald J\. Trump)\s+(DEM|REP)\s+([\d,]+)',line)
        if m:
            key=cols[m[2]=='REP'];v=int(m[3].replace(',',''))
            assert key not in rows[county] or rows[county][key]==v
            rows[county][key]=v
    df=pd.DataFrame.from_dict(rows,orient='index');assert len(df)==100 and not df.isna().any().any(),df
    columns.update(df.to_dict())
cert=pd.DataFrame(columns).sort_index();cert.index.name='county';cert.to_csv(root/'november_canvass.csv')
final=json.loads((root/'mitchell-results.txt').read_text())
for party,col in [('DEM','G24PREDHAR'),('REP','G24PRERTRU')]:
    row,=[r for r in final if r['cnm']=='US PRESIDENT (VOTE FOR 1)' and r['pty']==party]
    cert.at['37121',col]=int(row['vct'])
cert.to_csv(root/'county_canvass.csv')
old=pd.read_csv(RAW/'NC/county_screen.csv',dtype={'county':str}).pivot(index='county',columns='field',values='certified');dif=cert-old;print('canvass minus precinct',dif[(dif!=0).any(axis=1)])
b=pd.read_csv(RAW/'NC/block_votes.csv.gz',dtype={'GEOID20':str}).set_index('GEOID20');b['county']=b.index.str[:5];b['population']=float('nan')
target={c:v['certified'] for c,v in json.loads((RAW/'NC/vote_gate.json').read_text())['totals'].items()}
_,ledger=reconcile(b,cert,target,P['vote_gate'],FIELDS)
(root/'electoral.json').write_text(json.dumps(dict(flags=ledger['flags'],canvass_minus_fec=(cert.sum()-pd.Series(target)).to_dict(),canvass_minus_precinct=dif.loc[(dif!=0).any(axis=1)].to_dict('index')),indent=2))
pd.DataFrame(ledger['factors']).to_csv(root/'county_screen.csv',index=False)
print(ledger['flags'])
