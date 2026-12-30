from pathlib import Path
import json, hashlib, re, shutil, subprocess
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parent
def fetch(job):
    file,url=job
    dest=ROOT/file
    dest.parent.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(ROOT).free<105_000_000_000:raise ValueError("disk reserve")
    if not dest.is_file():
        tmp=dest.with_suffix(".part")
        subprocess.run(["curl","-fsSL","--retry","2","--max-time","180",url,"-o",str(tmp)],check=True)
        tmp.replace(dest)
    with dest.open('rb') as f:sha=hashlib.file_digest(f,"sha256").hexdigest()
    receipt=dest.with_name(dest.name+".receipt.json")
    if receipt.exists():
        prior=json.loads(receipt.read_text());assert prior['sha256']==sha and prior['url']==url
    else:receipt.write_text(json.dumps(dict(url=url,sha256=sha,retrieved=datetime.fromtimestamp(dest.stat().st_mtime,timezone.utc).isoformat()),indent=2))
    print(file,sha,flush=True)
if __name__=="__main__":
    base='https://www2.census.gov/geo/docs/maps-data/data/baf2020/'
    jobs=[]
    for file,state in re.findall(r'href="(BlockAssign_ST\d+_(\w\w).zip)"',(ROOT/'census-index.html').read_text()):
        if (ROOT.parent/'states'/(state+'.json')).exists():jobs.append((state+'/'+file,base+file))
    with ThreadPoolExecutor(3) as ex:list(ex.map(fetch,jobs))
