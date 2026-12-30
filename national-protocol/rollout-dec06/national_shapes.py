"""Stage the same published Census block polygon vintage as the pilot."""
from acquire import ROOT,fetch
import re,zipfile
from concurrent.futures import ThreadPoolExecutor
def stage(folder):
    archive=next(folder.glob('BlockAssign_ST*.zip'))
    code=re.search(r'ST(\d+)',archive.name)[1]
    file=f'tl_2024_{code}_tabblock20.zip'
    url='https://www2.census.gov/geo/tiger/TIGER2024/TABBLOCK20/'+file
    try:
        fetch((folder.name+'/'+file,url))
        with zipfile.ZipFile(folder/file) as z:assert z.testzip() is None
    except Exception as exc:print(folder.name,repr(exc),flush=True)
folders=sorted(p for p in ROOT.glob('??') if p.is_dir() and p.name not in ('AL','NC','PA','RI','TX'))
with ThreadPoolExecutor(2) as pool:list(pool.map(stage,folders))
