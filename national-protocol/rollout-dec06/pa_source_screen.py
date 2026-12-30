"""Compare VEST and bulk precincts; neither side is a substitute for the county canvass."""
import pandas as pd
import pyogrio
from acquire import ROOT
folder=ROOT.parent/'pilot-inputs/controls'
raw=pyogrio.read_dataframe(folder/'vest_pa_2020_v45.zip',read_geometry=False)
vest=raw.groupby('COUNTYFP')[['G20PREDBID','G20PRERTRU']].sum()
vest.index=['42'+str(i).zfill(3) for i in vest.index]
bulk=pd.read_csv(folder/'pa2020.txt',header=None,encoding='latin1',usecols=[2,8,11,15])
rows=bulk[(bulk[8]=='USP') & bulk[11].isin(['TRUMP','BIDEN'])].copy()
rows['county']=rows[2].map(lambda i:f'42{2*int(i)-1:03d}')
control=rows.groupby(['county',11])[15].sum().unstack()
records=[]
assert set(vest.index)==set(control.index) and len(vest)==67
for county in sorted(control.index):
    for field,name in [('G20PREDBID','BIDEN'),('G20PRERTRU','TRUMP')]:
        v=int(vest.loc[county,field]);b=int(control.loc[county,name])
        records.append(dict(county=county,candidate=name,vest=v,precinct_bulk=b,vest_minus_bulk=v-b,certified_county=None,certified_materiality='untested'))
df=pd.DataFrame(records)
df.to_csv(ROOT/'PA/precinct-source-comparison.csv',index=False)
print(df.groupby('candidate')[['vest','precinct_bulk','vest_minus_bulk']].sum().to_string())
print(df.sort_values('vest_minus_bulk',key=lambda x:x.abs(),ascending=False).head(10).to_string(index=False))
