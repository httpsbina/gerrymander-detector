"""Vendor the project ReCom runner and consume the validated rook edge table."""
from pathlib import Path
from preflight import HERE, sha

CORE=HERE.parent/"httpsbina/gerrymander-detector"
source=CORE/"src/chain/run_ensemble.py"
code=source.read_text()
a=code.index("ROOT = os.path.abspath(")
b=code.index("sys.path.insert(0, ROOT)",a)
code=code[:a]+'''from pathlib import Path
import sqlite3
ROOT = str(Path(__file__).resolve().parents[1] / "httpsbina" / "gerrymander-detector")
'''+code[b:]
key="if len(graph.nodes) != num_units:"
assert code.count(key)==1
code=code.replace(key,'''# The vote dataset fingerprints this edge table together with all unit attributes.
with sqlite3.connect(f"file:{dataset_path}?mode=ro", uri=True) as db:
    stored = db.execute("SELECT unit_a, unit_b FROM validated_rook_edges").fetchall()
indexes = dict(zip(gdf.UNIQUE_ID, gdf.index))
expected = {tuple(sorted((indexes[a], indexes[b]))) for a,b in stored}
actual = {tuple(sorted(edge)) for edge in graph.edges}
if len(expected) != len(stored) or actual - expected:
    raise ValueError("Geometry-derived edges disagree with validated topology")
for a, b in sorted(expected - actual):
    graph.add_edge(a,b)
if len(expected) != 25835 or num_units != 9360:
    raise ValueError("Unexpected Pennsylvania graph dimensions")

'''+key)
dest=HERE/"pa_runner.py"
if dest.exists():
    assert dest.read_text()==code
else:
    dest.write_text(code)
print("Upstream runner",sha(source),"PA runner",sha(dest))
