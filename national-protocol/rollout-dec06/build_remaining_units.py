"""Build a report-mode bundle from pinned Census inputs, preserving multipart blocks."""
import json,sys,zipfile,tempfile,shutil
from pathlib import Path
from overnight_geography import materialize,ROOT,N,digest
for st in sys.argv[1:]:
    folder=ROOT/st
    out=ROOT/'whole-block-bundles'/st
    out.parent.mkdir(exist_ok=True)
    if (out/'controls.json').exists():continue
    try:
        archive=next(folder.glob('tl_*_tabblock20.zip'))
        assert digest(archive)==json.loads(Path(str(archive)+'.receipt.json').read_text())['sha256']
        with tempfile.TemporaryDirectory(dir=out.parent) as wd:
            work=Path(wd);stage=work/st;stage.mkdir()
            with zipfile.ZipFile(archive) as z:
                for name in z.namelist():
                    if Path(name).name!=name:raise ValueError('unexpected archive path')
                z.extractall(work)
            cfg=json.loads((N/'states'/f'{st}.json').read_text())
            count,edges=materialize(folder,cfg,stage,next(work.glob('*.shp')))
            stage.rename(out)
            print(st,count,edges,flush=True)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(st,'failed',repr(exc),flush=True)
