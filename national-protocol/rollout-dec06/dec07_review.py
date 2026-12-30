"""Rebuild the RDH request list and check the paper table against archived results."""
import csv
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlparse

OUT = Path(__file__).resolve().parent
N = OUT.parent
PROJECT = N.parent
DRAFT = PROJECT/'redraw-comparison-20261124/PAPER_RESULTS_DRAFT.md'


def sha(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(file):
    return json.loads(file.read_text())


def write(name, rows):
    with (OUT/name).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def archives():
    local = {}
    for root in (N/'pilot-inputs', PROJECT/'pennsylvania-pilot-20261201/inputs',
                 PROJECT/'httpsbina/gerrymander-detector/data/external/rdh'):
        for path in root.rglob('*_gen_2020_blocks*.zip'):
            local.setdefault(path.name,path)
    rows = []
    for state_cfg in sorted((N/'states').glob('*.json')):
        state = state_cfg.stem
        for year in (2020,2024):
            meta = OUT/state/f'rdh-block-{year}.json'
            page = meta.with_suffix('.html') if meta.exists() else OUT/state/'rdh-catalog.html'
            receipt = load(page.with_suffix('.html.receipt.json'))
            assert sha(page) == receipt['sha256']
            data = load(meta) if meta.exists() else dict(page=receipt['url'],downloads=[])
            assert data['page'] == receipt['url']
            choices = {}
            for url in data['downloads']:
                filename = Path(parse_qs(urlparse(url).query)['document'][0]).name
                if filename.endswith('.zip'):
                    choices[filename] = url
            if choices:
                chosen = min(choices,key=lambda n:(n not in local,'_csv.zip' not in n,n))
            else:
                chosen = ''
            path = local.get(chosen)
            rows.append(dict(state=state,year=year,
                             status='archive on disk' if path else ('download needed' if chosen else 'catalog review'),
                             filename=chosen,download_url=choices.get(chosen,''),dataset_page=data['page'],
                             local_path=str(path.relative_to(PROJECT)) if path else '',
                             archive_sha256=sha(path) if path else '',catalog_retrieved=receipt['retrieved'],
                             catalog_sha256=receipt['sha256']))
    write('rdh-file-list.csv',rows)
    return rows


def draft_checks():
    paper = DRAFT.read_text()
    table = list(csv.DictReader((DRAFT.parent/'report/old_new_reference_table.csv').open()))
    checks = []
    for line in paper.splitlines():
        if not line.startswith(('| TX ', '| NC ')):
            continue
        label, model, parity, majority, gain = [s.strip() for s in line.strip('|').split('|')]
        state, contest = label.split(' ',1)
        subset = {r['quantity']:r for r in table if
                  (r['state'],r['contest'],r['swing'])==(state.lower(),contest.replace('U.S.','US'),model.lower().replace(' ','_'))}
        for text,quantity in [(parity,'Seats at parity'),(majority,'Majority tipping share'),(gain,'Maximum gain in a continuous window')]:
            r = subset[quantity]
            fields = ['old_map_value','new_map_value']+(['reference_median'] if quantity=='Seats at parity' else [])
            claimed = re.findall(r'[\d.]+',text)
            assert len(claimed) == len(fields)
            for token, field in zip(claimed,fields):
                digits = len(token.split('.')[1]) if '.' in token else 0
                ok = f'{float(r[field]):.{digits}f}' == token
                checks.append(dict(state=state,contest=contest,swing=model,quantity=quantity,field=field,
                                   draft=token,source_value=r[field],matches=ok))
    write('paper-table-check.csv',checks)
    assert len(checks)==56
    missing = [p for p in re.findall(r'\]\(([^)]+)\)',paper) if '://' not in p and not (DRAFT.parent/p).is_file()]
    return len(checks),sum(r['matches'] for r in checks),missing


def pa_review():
    campaign = PROJECT/'pennsylvania-pilot-20261201/campaign'
    end = load(campaign/'december-cutoff-report.json')
    audit = campaign/'diagnostics/00045000.json'
    assert sha(audit)==end['audit_sha256'] and len(end['final_heads'])==8
    assert set(end['committed_as_of'].values())=={45000}
    for boundary, passed in [(25000,39),(40000,48),(45000,48)]:
        data = load(campaign/'diagnostics'/f'{boundary:08d}.json')
        assert sum(r['passed'] for r in data['rows'])==passed and len(data['rows'])==48
    rows=[]
    for r in load(audit)['rows']:
        if 'carter_rank' in r:
            rows.append(dict(cohort=r['cohort'],metric=r['metric'],**r['carter_rank'],audit_sha256=sha(audit)))
    write('pa-legacy-enacted-comparison.csv',rows)
    with (OUT/'PA/certified-county-screen.csv').open() as f:
        screen = list(csv.DictReader(f))
    return len(rows),len(screen),sum(r['certified']=='' for r in screen)


if __name__=='__main__':
    from collections import Counter
    print(Counter(r['status'] for r in archives()))
    print(draft_checks())
    print(pa_review())
