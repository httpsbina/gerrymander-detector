"""Index RDH public county/block sources for each national candidate."""
import re,json,html
from concurrent.futures import ThreadPoolExecutor
from acquire import fetch,ROOT
def stage(folder):
    source=json.loads(next(folder.glob('*.pl.zip.receipt.json')).read_text())['url']
    name=source.split('/')[-2].replace('_','-').lower()
    url='https://redistrictingdatahub.org/state/'+name+'/'
    try:
        fetch((folder.name+'/rdh-catalog.html',url))
        hits=[]
        for link,title in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>([^<]+)</a>',(folder/'rdh-catalog.html').read_text(),re.I):
            if 'block' in title.lower() and 'election' in title.lower() and ('2020' in title or '2024' in title):
                hits.append({'title':html.unescape(title),'link':link})
        (folder/'rdh-index.json').write_text(json.dumps(hits,indent=2))
    except Exception as exc:print(folder.name,repr(exc),flush=True)
folders=[p for p in ROOT.iterdir() if p.is_dir() and len(p.name)==2]
with ThreadPoolExecutor(3) as pool:list(pool.map(stage,folders))
