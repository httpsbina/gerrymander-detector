"""Check projected polygons before invoking the release's unmodified enrollment gate."""
import json
from pathlib import Path
import subprocess
import sys

from enacted_repair import repair

HERE = Path(__file__).resolve().parent

def gate_command(release, state, tier, bundle_root, runs):
    source = bundle_root / state
    controls = json.loads((source / 'controls.json').read_text())
    import hashlib
    pin = hashlib.sha256((source / 'controls.json').read_bytes()).hexdigest()
    stage = HERE / 'block-repair-bundles' / pin / state
    report = HERE / 'geometry-audits' / f'{state}-{pin}-blocks.json'
    report.parent.mkdir(exist_ok=True)
    if not repair(source, stage, report, release):
        return dict(checks={'geometry_repair': {'status': 'fail', 'report': str(report),
                    'failed': json.loads(report.read_text())['failed']}})
    use = stage.parent if json.loads(report.read_text())['attempts'] else bundle_root
    return [sys.executable,'-Bu',str(release/'campaign.py'),'gate',state,tier,str(use),str(runs)]

if __name__ == '__main__':
    release, state, tier, source, runs = sys.argv[1:]
    result = gate_command(Path(release),state,tier,Path(source),Path(runs))
    if isinstance(result, dict):
        print(json.dumps(result,indent=2))
        sys.exit(1)
    sys.exit(subprocess.call(result))
