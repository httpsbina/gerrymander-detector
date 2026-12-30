"""Transfer counts only after verifying identical per-draw payloads and both receipt chains."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent
trials=p.parent/'surcharge-selection/PA'
results=p/'PA-certified-shares'
a=json.loads((results/'1.0.json').read_text())
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
for row in a['chains']:
    chain=f"chain-{row['chain']}"
    parent=[None,None]
    for i in range(100,row['step']+1,100):
        folders=[trials/w/chain/f'{i:08d}' for w in ('1.0','1.5')]
        receipts=[json.loads((f/'receipt.json').read_text()) for f in folders]
        assert receipts[0]['files']==receipts[1]['files']
        for j,(folder,r) in enumerate(zip(folders,receipts)):
            assert r['end']==i and r['parent']==parent[j] and r['identity']['chain']==row['chain'] and r['identity']['run']['weight']==(1.0,1.5)[j]
            assert all(sha(folder/n)==h for n,h in r['files'].items())
            parent[j]=sha(folder/'receipt.json')
    assert parent[0]==row['head']
    row['head']=parent[1]
a.update(weight=1.5,verified_duplicate_of=1.0,verified_segments=240)
file=results/'1.5-equivalent.json'
file.write_text(json.dumps(a,indent=2)+'\n')
