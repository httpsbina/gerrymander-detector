"""Read public publisher field descriptions and allocation notes before requesting archives."""
import re,html
from concurrent.futures import ThreadPoolExecutor
from acquire import ROOT,fetch
jobs={}
for p in ROOT.glob('??/rdh-block-*.html'):
    for url in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>Open metadata',p.read_text()):
        url=html.unescape(url)
        if url.startswith('https://redistrictingdatahub.org/wp-content/') and url.endswith('.txt'):
            jobs[(p.parent.name+'/'+url.split('/')[-1],url)]=None
def get(job):
    try:fetch(job)
    except Exception as exc:print(job,repr(exc),flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(get,jobs))
