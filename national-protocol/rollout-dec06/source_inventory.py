"""Index raw inputs and map candidates; record derivatives separately from source evidence."""
from pathlib import Path
from datetime import datetime,timezone
from acquire import ROOT
import json,csv,hashlib,html,re
N=ROOT.parent
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
receipts=[]
for f in sorted(ROOT.glob('**/*.receipt.json')):
    r=json.loads(f.read_text())
    if 'url' in r and 'retrieved' in r:receipts.append(dict(path=str(f.relative_to(N)).removesuffix('.receipt.json'),url=r['url'],retrieved=r['retrieved'],sha256=r['sha256'],date_basis='download'))
for name,entry in json.loads((N/'control-transcriptions/source-manifest.json').read_text()).items():
    f=N/'pilot-inputs'/'controls'/name
    if not f.is_file():continue
    assert sha(f)==entry['sha256']
    receipts.append(dict(path=str(f.relative_to(N)),url=entry['url'],retrieved=datetime.fromtimestamp(f.stat().st_mtime,timezone.utc).isoformat(),sha256=entry['sha256'],date_basis='retained local timestamp'))
for f in sorted((N/'pilot-data').glob('??/evidence.json')):
    for r in json.loads(f.read_text()).get('source_inputs',[]):
        receipts.append(dict(path=r.get('file',r.get('filename',f'{f.parent.name}/see evidence.json')),url=r.get('url',r.get('source_page')),retrieved=r.get('retrieved',r.get('retrieved_at',r.get('local_file_timestamp',r.get('downloaded_utc',r.get('downloaded_at'))))),sha256=r['sha256'],date_basis='see '+str(f.relative_to(N))))
with (ROOT/'source-inventory.csv').open('w') as out:
    w=csv.DictWriter(out,fieldnames=receipts[0]);w.writeheader();w.writerows(receipts)
for folder in ROOT.glob('??'):
    if not folder.is_dir():continue
    doc=(folder/'rdh-catalog.html').read_text()
    links=set()
    for url,title in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>([^<]+)</a>',doc,re.I):
        title=html.unescape(title.strip())
        if '/dataset/' in url and 'congressional' in title.lower() and not any(x in title.lower() for x in ('cvap','turnout','socioeconomic','2010','acs','incumbent','election results','block group')):links.add((title,url))
    (folder/'reference-plan-candidates.json').write_text(json.dumps([dict(title=t,url=u) for t,u in sorted(links)],indent=2))
