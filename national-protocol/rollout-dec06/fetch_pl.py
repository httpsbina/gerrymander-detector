from acquire import ROOT,fetch
from concurrent.futures import ThreadPoolExecutor
import re
states="AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
names="Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware District_of_Columbia Florida Georgia Hawaii Idaho Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota Mississippi Missouri Montana Nebraska Nevada New_Hampshire New_Jersey New_Mexico New_York North_Carolina North_Dakota Ohio Oklahoma Oregon Pennsylvania Rhode_Island South_Carolina South_Dakota Tennessee Texas Utah Vermont Virginia Washington West_Virginia Wisconsin Wyoming".split()
jobs=[]
for state,name in zip(states,names,strict=True):
    if not (ROOT.parent/'states'/f'{state}.json').is_file():continue
    assert f'href="{name}/"' in (ROOT/'pl-index.html').read_text()
    file=f'{state.lower()}2020.pl.zip'
    jobs.append((state+'/'+file,f'https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/{name}/{file}'))
with ThreadPoolExecutor(3) as ex:
    futures={ex.submit(fetch,x):x for x in sorted(jobs,key=lambda x:x[0][:2] not in ['AL','RI','TX','NC','PA'])}
    for f,x in futures.items():
        try:f.result()
        except Exception as e: print(x[0],str(e),flush=True)
