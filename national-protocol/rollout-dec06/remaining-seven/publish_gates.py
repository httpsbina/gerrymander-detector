import csv, json, os, sys, tempfile
from pathlib import Path
here = Path(__file__).resolve().parent
status = here.parents[1] / 'status.csv'
with status.open() as file:
    rows = list(csv.DictReader(file))
for state in sys.argv[1:]:
    receipt = here / f'{state}-gate.json'
    gate = json.loads(receipt.read_text())
    assert all(check['status'] == 'pass' for check in gate['checks'].values())
    assert (here.parent/'county-controls/production-routes'/f'{state}.json').is_file()
    entries = [row for row in rows if row['state'] == state]
    assert len(entries) == 3
    for row in entries:
        if row['enrollment'] != 'enrolled':
            row.update(protocol='1.0.4', enrollment='enrolled', electoral_gate='pass', geography_gate='pass', gate_failures='{}',
                       gate_report=str(receipt.relative_to(here.parents[1])), county_control_review=str(receipt.relative_to(here.parents[1])),
                       status='enrolled; baseline queued' if row['tier']=='baseline' else 'enrolled; awaiting feasibility')
with tempfile.NamedTemporaryFile(mode='w',dir=status.parent,delete=False,newline='') as file:
    writer=csv.DictWriter(file,rows[0]); writer.writeheader(); writer.writerows(rows)
os.chmod(file.name,status.stat().st_mode);os.replace(file.name,status)
