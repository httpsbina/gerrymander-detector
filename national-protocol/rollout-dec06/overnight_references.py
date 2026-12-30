"""Audit whole-block congressional assignments against the state PL rosters."""
from contextlib import ExitStack
import gzip
import json
from pathlib import Path
import zipfile

import pandas as pd

ROOT = Path(__file__).resolve().parent


def partition(session, folders):
    with zipfile.ZipFile(ROOT / f'cd{session}.zip') as archive, ExitStack() as files:
        member, = [n for n in archive.namelist() if 'national' in n.lower()]
        handles = {}
        with archive.open(member) as source:
            fields = source.readline().strip().split(b',')
            id_col, district_col = fields.index(b'GEOID'), fields.index(b'CDFP')
            for raw in source:
                row = raw.rstrip().split(b',')
                block = row[id_col]
                state = block[:2]
                if state not in folders:
                    continue
                if state not in handles:
                    path = folders[state] / f'cd{session}-blocks.csv.gz'
                    handle = files.enter_context(gzip.open(path, 'wb', compresslevel=1))
                    handle.write(f'block,cd{session}\n'.encode())
                    handles[state] = handle
                handles[state].write(block + b',' + row[district_col] + b'\n')


def audit(folder):
    residents = pd.read_csv(folder / 'residents.csv.gz', dtype={'block': str}).set_index('block', verify_integrity=True)
    data = residents[['population']].copy()
    report = {'state': folder.name, 'blocks': len(data), 'sources': {}, 'plans': {}}
    for i in (118,119,120):
        field = f'cd{i}'
        report['sources'][field] = json.loads((ROOT / f'{field}.zip.receipt.json').read_text())
        plan = pd.read_csv(folder / f'{field}-blocks.csv.gz', dtype=str).set_index('block', verify_integrity=True)
        assert plan.index.symmetric_difference(data.index).empty
        data[field] = plan[field]
        sums = data.groupby(field).population.sum()
        sums = sums[sums > 0]
        report['plans'][field] = {'count':len(sums), 'resident_population_by_district':sums.to_dict(),
                                  'resident_max_deviation':float((sums / sums.mean() - 1).abs().max())}
    for left, right in [('cd118','cd119'),('cd119','cd120')]:
        changed = data[left].ne(data[right])
        report[f'{left}_to_{right}'] = {'blocks_changing_label':int(changed.sum()),
                                         'residents_changing_label':int(data.loc[changed, 'population'].sum())}
    if folder.name == 'CA':
        archive = next(folder.glob('state_PL94*Block_csv.zip'))
        with zipfile.ZipFile(archive) as z:
            member, = [n for n in z.namelist() if n.endswith('_Block.csv')]
            with z.open(member) as f:
                adjusted = pd.read_csv(f,usecols=['BLOCK20','Population P2'],dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True)
        assert adjusted.index.symmetric_difference(data.index).empty
        pop = adjusted['Population P2'].reindex(data.index)
        controls = pd.read_csv(next(folder.glob('*counties_summary.csv')),dtype={'COUNTY20':str}).set_index('COUNTY20')
        assert pop.sum() == controls.at['999','Population']
        assert (pop.groupby(pop.index.str[2:5]).sum() == controls.drop('999').Population.sort_index()).all()
        report['adjusted_population'] = int(pop.sum())
        for field in ('cd119','cd120'):
            counts = pop.groupby(data[field]).sum()
            counts = counts[counts>0]
            report['plans'][field]['adjusted_max_deviation'] = float((counts/counts.mean()-1).abs().max())
            report['plans'][field]['adjusted_population_by_district'] = counts.to_dict()
        report['sources']['adjusted_population'] = json.loads(Path(str(archive)+'.receipt.json').read_text())
    (folder/'overnight-reference-audit.json').write_text(json.dumps(report, indent=2)+'\n')
    print(folder.name, len(data), report['cd119_to_cd120'], flush=True)


if __name__ == '__main__':
    folders = {next(p.glob('BlockAssign_ST*.zip')).name.split('_')[1][2:].encode():p for p in ROOT.iterdir() if p.is_dir() and len(p.name)==2}
    assert len(folders)==44
    for session in (120,118):
        partition(session, folders)
    for folder in sorted(folders.values(), key=lambda p:(p.name!='CA',int(json.loads((ROOT.parent/'states'/f'{p.name}.json').read_text())['district_count']))):
        try:
            audit(folder)
        except Exception as exc:
            print(folder.name, type(exc).__name__, str(exc),flush=True)
