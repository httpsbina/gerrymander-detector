"""Rebuild the PA vote derivative and compare every SQLite data table."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from prepare_votes import build
from preflight import HERE, sha


def verify(reference, replay):
    for name in ("county_controls.csv",):
        if (reference / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f"Replayed control differs: {name}")
    names = ("precincts.gpkg", "allocation.json")
    for path in (reference, replay):
        if json.loads((path / names[1]).read_text())["dataset_sha256"] != sha(path / names[0]):
            raise ValueError("Unexpected GeoPackage fingerprint")
    first, second = [json.loads((path / names[1]).read_text()) for path in (reference, replay)]
    first.pop("dataset_sha256")
    second.pop("dataset_sha256")
    if first != second:
        raise ValueError("Source or allocation receipt differs")
    with sqlite3.connect(f"file:{reference / names[0]}?mode=ro", uri=True) as conn:
        conn.execute("ATTACH DATABASE ? AS replay", (f"file:{replay / names[0]}?mode=ro",))
        schema = "SELECT type, name, tbl_name, sql FROM {}.sqlite_master ORDER BY type,name"
        if list(conn.execute(schema.format("main"))) != list(conn.execute(schema.format("replay"))):
            raise ValueError("GeoPackage schemas differ")
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for table in tables:
            fields = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            if table == "gpkg_contents":
                fields.remove("last_change")
            columns = ", ".join('"' + name + '"' for name in fields)
            # Preserve duplicate multiplicities as well as all attribute and geometry bytes.
            select = f'SELECT {columns}, count(*) FROM {{}}."{table}" GROUP BY {columns}'
            for left, right in (("main", "replay"), ("replay", "main")):
                query = select.format(left) + " EXCEPT " + select.format(right) + " LIMIT 1"
                if conn.execute(query).fetchone() is not None:
                    raise ValueError(f"Replayed table content differs: {table}")
    return {"tables_compared": sorted(tables), "excluded_field": "gpkg_contents.last_change",
            "source_sha256": first["source_sha256"], "reference_file_sha256": sha(reference / names[0]),
            "replay_file_sha256": sha(replay / names[0])}


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        target = Path(temp) / "rebuilt"
        build(target)
        print(json.dumps(verify(HERE / "paired-inputs", target), indent=2))
