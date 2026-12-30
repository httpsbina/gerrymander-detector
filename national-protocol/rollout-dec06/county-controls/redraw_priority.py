"""Order eligible states by the actual reference assignments checked at enrollment."""
import csv
from functools import lru_cache
import json
from pathlib import Path

REDRAW = ('AL','NC','CA','TX','LA','FL','OH','TN','UT')

NATIONAL = Path(__file__).resolve().parents[2]

@lru_cache(maxsize=256)
def reference_plans(path, mtime):
    report = json.loads(path.read_text())
    checks = report.get('checks', report)
    plans = tuple(key.partition('/')[2] for key, result in checks.items()
                  if key.startswith('assignment/') and result.get('status') == 'pass')
    if not plans:
        raise ValueError(f'No verified reference assignments in {path}')
    return plans

def enrolled_order():
    with (NATIONAL/'status.csv').open() as stream:
        rows = [row for row in csv.DictReader(stream)
                if row['tier']=='baseline' and row['enrollment']=='enrolled']
    def key(row):
        gate = NATIONAL/row['gate_report']
        stat = gate.stat()
        plans = reference_plans(gate, stat.st_mtime_ns)
        return (REDRAW.index(row['state']) if row['state'] in REDRAW else len(REDRAW), stat.st_birthtime, row['state'])
    return [row['state'] for row in sorted(rows, key=key)]

def ordered_slots(tasks, order):
    """Keep constrained slots in rotation while filling baseline slots in priority order."""
    rank = {state:i for i,state in enumerate(order)}
    baselines = iter(sorted((task for task in tasks if task[1]=='baseline' and task[0] in rank),
                            key=lambda task:rank[task[0]]))
    return [next(baselines) if tier=='baseline' else (state,tier)
            for state,tier in tasks if tier!='baseline' or state in rank]
