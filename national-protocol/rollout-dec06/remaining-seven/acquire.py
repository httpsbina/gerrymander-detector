"""Retrieve named official inputs with byte-level provenance."""
import hashlib,json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
name,url=sys.argv[1:]
dest=Path(__file__).resolve().parent/name
tmp=dest.with_suffix(dest.suffix+'.part')
subprocess.run(['curl','--fail','--silent','--show-error','--location','--max-time','55',url,'-o',str(tmp)],check=True)
data=tmp.read_bytes()
assert data.startswith(b'%PDF') if name.endswith('.pdf') else data.startswith(b'PK')
tmp.replace(dest)
Path(str(dest)+'.receipt.json').write_text(json.dumps(dict(url=url,retrieved_utc=datetime.now(timezone.utc).isoformat(),sha256=hashlib.sha256(data).hexdigest()),indent=2)+'\n')
