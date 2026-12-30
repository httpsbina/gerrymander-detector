"""Stage public, version-pinned national precursors without treating precincts as blocks."""
import json, csv, os, sys, hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from acquire import ROOT, fetch
N=ROOT.parent
sys.path.insert(0,str(N))
from pilot_votes import workbook
states=[p.stem for p in sorted((N/'states').glob('*.json'))]
pilot={'NC','RI','AL','PA','TX'}
sources=['https://www.fec.gov/documents/4228/federalelections2020.xlsx','https://www.fec.gov/documents/5645/2024presgeresults.xlsx']
for url in sources:fetch((url.split('/')[-1],url))
rows20=workbook(ROOT/'federalelections2020.xlsx',9)
rows24=workbook(ROOT/'2024presgeresults.xlsx',1)
metadata='https://dataverse.harvard.edu/api/datasets/:persistentId/versions/45.0?persistentId=doi:10.7910/DVN/K7760H'
fetch(('vest45.json',metadata))
files=json.loads((ROOT/'vest45.json').read_text())['data']['files']
def digest(path,kind='sha256'):
    with open(path,'rb') as stream:return hashlib.file_digest(stream,kind).hexdigest()
def state_bundle(state):
    folder=ROOT/state
    target=N/'pilot-data'/state
    target.mkdir(exist_ok=True,parents=True)
    rows=[r for r in rows20 if r.get('D')==state and r.get('G') in ['Biden','Trump'] and r.get('K')]
    totals={f'pres2020_{party}':sum(int(r['K']) for r in rows if r['G']==name) for party,name in [('D','Biden'),('R','Trump')]}
    row,=[r for r in rows24 if r.get('A')==state]
    for party,name in [('D','HARRIS'),('R','TRUMP')]:
        key,=[k for k,v in rows24[0].items() if v==name]
        totals['pres2024_'+party]=int(row[key])
    assert min(totals.values())>0
    obj={'certified_votes':totals,'2020_ballot_lines':rows,'2024_row':row,'inputs':[json.loads((ROOT/(u.split('/')[-1]+'.receipt.json')).read_text()) for u in sources]}
    (folder/'fec.json').write_text(json.dumps(obj,indent=2))
    if state in pilot:return
    for name,dest in [('fec.json','fec.json'),('residents.csv.gz','resident_blocks.csv.gz'),('census.csv','census.csv')]:
        if not (target/dest).exists():os.link(folder/name,target/dest)
        assert digest(folder/name)==digest(target/dest)
    url=json.loads(next(folder.glob('*.pl.zip.receipt.json')).read_text())['url']
    evidence={'census':dict(url=url,file='census.csv',dataset='2020_PL94_171_P1_total'),'resident_blocks':dict(url=url,file='resident_blocks.csv.gz')}
    for year,url in zip([2020,2024],sources):evidence[f'pres{year}']=dict(url=url,file='fec.json')
    census=int(next(csv.DictReader((folder/'census.csv').read_text().splitlines()))['P1_001N'])
    (target/'controls.json').write_text(json.dumps(dict(state=state,pl94_resident_total=census,certified_votes=totals,sources=evidence,files={n:digest(target/n) for n in ('census.csv','resident_blocks.csv.gz','fec.json')}),indent=2))
    record,=[f['dataFile'] for f in files if f['dataFile']['filename']==state.lower()+'_2020.zip']
    url='https://dataverse.harvard.edu/api/access/datafile/'+str(record['id'])
    fetch((f'{state}/vest2020.zip',url))
    assert digest(folder/'vest2020.zip','md5')==record['md5']
def run(st):
    try:state_bundle(st)
    except Exception as exc:print(st,repr(exc),flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(run,states))
