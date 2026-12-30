"""Count resident populations of disconnected Tennessee reference components."""
import csv
import hashlib
import json
import sqlite3
from pathlib import Path

import networkx as nx

shift = Path(__file__).resolve().parent
bundle = shift.parent / "county-controls/bundles/TN"
with sqlite3.connect(f"file:{bundle}/units.gpkg?mode=ro", uri=True) as db:
    rows = db.execute("SELECT unit_id, pl94_population, cd119, cd120 FROM units").fetchall()
graph = nx.Graph()
graph.add_nodes_from(row[0] for row in rows)
with (bundle / "rook.csv").open() as stream:
    graph.add_edges_from((r["left"], r["right"]) for r in csv.DictReader(stream))
pop = {row[0]: row[1] for row in rows}
report = {}
for index, plan in [(2, "cd119"), (3, "cd120")]:
    report[plan] = {}
    for district in sorted({row[index] for row in rows}):
        units = {row[0] for row in rows if row[index] == district}
        parts = sorted(nx.connected_components(graph.subgraph(units)), key=len, reverse=True)
        if len(parts) > 1:
            report[plan][district] = [
                dict(units=len(part), residents=sum(pop[u] for u in part),
                     component_sha256=hashlib.sha256(json.dumps(sorted(part)).encode()).hexdigest(),
                     example=min(part), counties=sorted({u[:5] for u in part}))
                for part in parts
            ]
(shift / "TN-reference-components.json").write_text(json.dumps(report, indent=2) + "\n")
for plan, districts in report.items():
    print(plan, {d: [(v['units'], v['residents']) for v in parts] for d, parts in districts.items()})
