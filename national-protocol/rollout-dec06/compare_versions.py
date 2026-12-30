import json,sys,os,pandas as pd
from pathlib import Path
R=Path(__file__).resolve().parent
N=R.parent
sys.path.insert(0,str(R/'prospective'))
from gate_checks import inspect
from protocol import digest,county_calibration,raw_blocks
from statewide_only import calibrate
results={}
for s in ['TX','NC','PA','RI','AL']:
    cfg=json.loads((N/'states'/f'{s}.json').read_text());prod=N/'pilot-data'/s
    folder=R/'draft-inputs'/s;folder.mkdir(parents=True,exist_ok=True)
    for f in prod.iterdir():
        if f.name!='controls.json' and not (folder/f.name).exists():(folder/f.name).symlink_to(f)
    controls=json.loads((prod/'controls.json').read_text())
    if s=='RI':
        old=json.loads((N/'pilot-inputs/RI/county_review.json').read_text())['source']
        records=[]
        for col,field in zip(['G20PREDBID','G20PRERTRU','G24PREDHAR','G24PRERTRU'],['pres2020_D','pres2020_R','pres2024_D','pres2024_R']):
            records.append(dict(field=field,certified=old[col+'_federal'],in_block_source='included'))
        f=folder/'federal-returns.csv';pd.DataFrame(records).to_csv(f,index=False)
        controls['files'][f.name]=digest(f)
        controls['sources']['statewide_only']=dict(file=f.name,url='https://www.ri.gov/election/results/2024/general_election/data/',other_year='https://www.ri.gov/election/results/2020/general_election/data/')
        official=pd.read_csv(prod/'county_returns.csv',dtype={'county':str}).set_index('county')
        res,log=calibrate(raw_blocks(controls,folder),official,controls['certified_votes'],pd.DataFrame(records).set_index('field'),json.load(open(N/'protocol.json'))['vote_gate'],list(official.columns))
        (R/s/'draft-ledger.json').write_text(json.dumps(log,indent=2))
        res.to_csv(R/s/'draft-combined.csv.gz',index_label='block')
    (folder/'controls.json').write_text(json.dumps(controls,indent=2))
    test=inspect(cfg,folder);(R/s/'gate103.json').write_text(json.dumps(test,indent=2))
    results[s]={k:v for k,v in test.items() if v['status']!='pass'}
print(json.dumps(results,indent=2))
