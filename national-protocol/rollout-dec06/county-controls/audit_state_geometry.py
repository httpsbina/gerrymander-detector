"""Apply the same strict repair screen to each available national state bundle."""
import csv,json,sys
from pathlib import Path
from enacted_repair import repair,digest
here=Path(__file__).resolve().parent
n=here.parents[1];r=here.parent
out=here/'geometry-audits';out.mkdir(exist_ok=True)
with (n/'status.csv').open() as f:states=sorted({v['state'] for v in csv.DictReader(f)})
for st in sys.argv[1:] or states:
    paths=[r/'whole-block-bundles'/st,here/'followup-bundles'/st,here/'bundles'/st,r/'overnight-bundles'/st,n/'pilot-data'/st,r/'rdh-website'/st/'report-bundle']
    src=next((p for p in paths if (p/'units.gpkg').is_file() and (p/'controls.json').is_file()),None)
    path=out/f'{st}.json'
    if not src:path.write_text(json.dumps({'state':st,'status':'units unavailable'})+'\n');continue
    dst=here/'block-repair-bundles'/digest(src/'controls.json')/st
    receipt=out/f'{st}-{digest(src/"controls.json")}-blocks.json'
    try:
        repair(src,dst,receipt)
        result=json.loads(receipt.read_text());result.update(source=str(src),state=st)
        result['status']='held' if result['failed'] else 'repaired; full gate pending' if result['attempts'] else 'valid'
        gate=here/f'{st}-block-gate.json'
        if dst.exists() and gate.is_file():
            enrolled=json.loads(gate.read_text())
            if enrolled.get('identity',{}).get('inputs',{}).get('controls.json')==digest(dst/'controls.json') and all(x['status']=='pass' for x in enrolled['checks'].values()):
                result['status']='repaired; enrolled';result['gate']=str(gate)
    except Exception as exc:result=dict(state=st,source=str(src),status='error',reason=str(exc))
    path.write_text(json.dumps(result,indent=2)+'\n')
    print(st,result['status'],flush=True)
