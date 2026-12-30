"""Refresh overnight report-mode receipts, review groups and checkpoint notes."""
from collections import defaultdict
import fcntl
import json
from pathlib import Path
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from overnight_status import N, ROOT, update

PILOT={'NC','RI','AL','TX','PA'}


def replace_section(path,tag,body):
    begin=f'<!-- {tag} begin -->'
    end=f'<!-- {tag} end -->'
    block='\n'.join([begin,body.rstrip(),end])
    text=path.read_text()
    if begin in text:
        first,rest=text.split(begin,1)
        _,last=rest.split(end,1)
        new=first+block+last
    else:new=text.rstrip()+'\n\n'+block+'\n'
    if new!=text:
        tmp=path.with_suffix('.overnight-tmp')
        tmp.write_text(new)
        tmp.replace(path)


def main():
    from overnight_trial_table import main as refresh_trials
    refresh_trials()
    update()
    groups=defaultdict(list); done=[]; waiting=[]; excluded=[]
    for folder in sorted(ROOT.glob('??')):
        if not folder.is_dir() or folder.name in PILOT|{'CA'}:continue
        state=folder.name;p=folder/'overnight-geography'
        if (p/'report.json').exists():
            d=json.loads((p/'report.json').read_text())
            issues=[k for k,v in d.items() if (k=='connected' or k.startswith('contiguity/') or k in ('unit_geometry','population','population_points','reference_history')) and v['status']!='pass']
            done.append(state)
            if issues:groups['Graph, reference contiguity or population check failed; inspect state gate before proposing any manual edge'].append(state)
            else:groups['Report-mode geometry checks pass on the inventoried units; verify congressional population basis and complete electoral inputs before enrollment'].append(state)
        elif (p/'hold.json').exists():
            reason=json.loads((p/'hold.json').read_text())['reason']
            if 'VTD' in reason:
                cov=json.loads((folder/'overnight-vtd-coverage.json').read_text())
                if cov['unlisted']['blocks']:reason='Unlisted or missing VTD assignments; obtain statewide precinct-to-block coverage'
                elif cov['ZZZZZZ']['residents']:reason='Residents in Census no-VTD areas; document unit construction before accepting the geography'
                else:reason='Zero-resident no-VTD polygons; retain all blocks in report-mode build'
            elif 'roster mismatch' in reason:reason='County geometry filter retry queued'
            elif 'Block split' in reason:reason='A source block spans disconnected polygon components; verify the block against the original state geography'
            groups[reason].append(state)
            waiting.append(state)
        else:excluded.append(state)
    review='### December 8 report-mode geography\n\n'+'\n'.join(f'- {k}. {", ".join(v)}.' for k,v in groups.items())
    notes='### December 8 overnight work in progress\n\n'+f'Completed geographic report-mode builds outside the pilot and California ({len(done)}): '+', '.join(done)+'.\n\n'
    notes+='TODO: finish pending builds and verify state-specific population controls, await TX/PA county deliveries, finish all selection trials and record the selected weight or ineligibility. CA is enrolled and its baseline is queued behind the pilot. The California source discrepancy was resolved with the certified supplement. RDH archive access is held after HTTP 403.'
    if (ROOT/'surcharge-selection/no-qualifying-weight.json').is_file():
        queue=json.loads((N/'pilot-queue/CA-baseline-104.json').read_text())
        notes+=f"\n\nSelection completed with no qualifying weight. The six constrained tiers are held. The California baseline queue reports {queue['status']}. Current TODO: verify California's next diagnostic receipt, check the TX and PA inboxes and deliver the morning handoff."
        notes=notes.replace('await TX/PA county deliveries, finish all selection trials and record the selected weight or ineligibility. CA is enrolled and its baseline is queued behind the pilot.', 'await TX/PA county deliveries and resolve report-mode holds.')
    with (N/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        replace_section(N/'REVIEW_QUEUE.md','overnight-geometry',review)
        replace_section(N.parent/'HANDOFF.md','overnight-builds',notes)
if __name__=='__main__':
    main()
    from datetime import time as clock_time
    now=datetime.now(ZoneInfo('America/New_York'))
    if now.date().isoformat()=='2026-12-08' and clock_time(8,45)<=now.time()<=clock_time(9):
        from overnight_final import report
        report(now)
