"""Recover AL scorer validation and retry RI counts held before launch; keep TX timing last."""
import json
from pathlib import Path
import shutil
import sys
import time

out=Path(__file__).resolve().parent
root=out.parents[1]
sys.path[:0]=[str(root),str(out)]
from run_pilot import launch,note,status
from state_capacity import host_slot,sweep
from mac_sweep import priority

if __name__=='__main__':
    priority()
    with host_slot():
        al=out/'AL'
        success=False
        for attempt in (1,2):
            try:
                if not (al/'matched.json').exists():
                    launch([root/'validate_baseline_replay.py','AL',al],al/f'replay-{attempt}.log',True)
                break
            except RuntimeError as exc:
                note(f'AL independent replay attempt {attempt}: {exc}.')
                if 'pressure' not in str(exc).lower():break
                # TX validation uses its own pressure guard.
                while not (out/'TX-engineering/matched.json').exists() and 'TX-engineering blocked' not in (out/'controller.log').read_text():time.sleep(5)
        # The engineering validation may overlap, but all 20-minute windows are isolated.
        while not (out/'TX-engineering/matched.json').exists() and 'TX-engineering blocked' not in (out/'controller.log').read_text():time.sleep(5)
        for n in (12,15):
            path=out/'RI/compact'/f'{n}-workers.json'
            prior=json.loads(path.read_text())
            archived=path.with_name(f'{n}-before-warmup.json')
            if prior.get('warmed')==0 and prior.get('peak_pressure')==2 and not archived.exists():
                path.rename(archived)
        ri=sweep('RI',[1,4,8,12,15],out/'RI/bundle')
        note(f"RI recovered the two previously held starts after cooldown. Selected width {ri['workers']}.")
        if (al/'matched.json').exists():
            result=json.loads((al/'matched.json').read_text())
            note(f"AL verified {result['draws']} independent baseline proposals, all score traces and all tier feasibility decisions. Its original compactness initializer exhausted its budget.")
            status('AL','enrolled; compact validation passed; measuring own capacity')
            selection=sweep('AL',[1,4,8,12,15],al/'bundle')
            if selection['workers']:
                from compact_dispatch import wave
                wave('AL',first_batch=True)
                success=True
                status('AL',f"enrolled; dispatched at measured width {selection['workers']}")
                note(f"AL dispatched at {selection['workers']} workers. See tier-specific startup holds if recorded.")
            else:status('AL','enrolled; no qualifying state-specific compact width')
        else:note('AL compact benchmark still gated by the incomplete matched replay.')
    while success and not (out/'dispatch-order.json').exists():time.sleep(5)
    if success:
        from compact_dispatch import wave
        while True:
            with host_slot():
                if not wave('AL'):break
