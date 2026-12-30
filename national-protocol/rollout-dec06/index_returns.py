from acquire import ROOT,fetch
import json,re,html
from concurrent.futures import ThreadPoolExecutor
jobs=[]
for folder in sorted(ROOT.glob('??')):
    if not folder.is_dir():continue
    links=json.loads((folder/'rdh-index.json').read_text())
    for year in ['2020','2024']:
        matches={r['link'] for r in links if r['title'].lower().startswith(year+' general election') and 'results disaggregated' in r['title'].lower()}
        for i,url in enumerate(sorted(matches)):
            suffix='' if i==0 else '-alternative'+str(i)
            jobs.append((folder.name+'/rdh-block-'+year+suffix+'.html',url))
def index(job):
    try:
        fetch(job)
        file=ROOT/job[0]
        hrefs=sorted(set(html.unescape(s) for s in re.findall(r'href="(/download/\?[^"]+)"',file.read_text())))
        file.with_suffix('.json').write_text(json.dumps(dict(page=job[1],downloads=['https://redistrictingdatahub.org'+p for p in hrefs]),indent=2))
    except Exception as e:print(job,repr(e),flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(index,jobs))
