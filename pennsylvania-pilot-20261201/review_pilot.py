"""Audit each complete Pennsylvania wave and continue the same eight chains on failure."""
import csv
import fcntl
import io
import json
import subprocess
import sys

from audit_wave import audit, save_new
from run_pilot import ENV, HERE, JOBS


def publish(result, prior, directory):
    end = result["states_per_chain"]
    before = {(r["cohort"], r["metric"]): r for r in prior["rows"]} if prior else {}
    columns = ["state", "cohort", "metric", "rank_split_rhat", "bulk_ess", "tail_ess",
               "bulk_ess_change", "tail_ess_change", "ess_declines", "passed"]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    passed, declines = 0, []
    for row in result["rows"]:
        previous = before.get((row["cohort"], row["metric"]), {})
        compact = {key: row[key] for key in columns if key in row}
        falling = []
        for key in ("bulk_ess", "tail_ess"):
            if previous.get(key) is not None and row[key] is not None:
                change = row[key] - previous[key]
                compact[key + "_change"] = change
                if change < 0:
                    falling.append(key)
        compact["ess_declines"] = ", ".join(falling)
        writer.writerow(compact)
        passed += row["passed"]
        if falling:
            declines.append(f"{row['cohort']} / {row['metric']} ({', '.join(falling)})")
    path = directory / f"{end:08d}.csv"
    if not path.exists():
        save_new(path, stream.getvalue())
    elif path.read_bytes() != stream.getvalue().encode():
        raise ValueError(f"Changed table at {path}")
    heading = f"## Pennsylvania pilot at {end:,} states per chain"
    handoff = HERE.parent / "HANDOFF.md"
    if heading not in handoff.read_text():
        relative = path.relative_to(HERE.parent)
        delta = ("First matched audit." if not prior else
                 f"Compared with {prior['states_per_chain']:,}. ESS declines: " + (", ".join(declines) or "none") + ".")
        with handoff.open("a") as note:
            note.write(f"\n{heading}\n\n{passed}/{len(result['rows'])} cohort/metric rows passed. "
                       f"{delta} [Full diagnostics and ESS changes]({relative})\n")
    return passed == len(result["rows"])


def main():
    root = HERE / "campaign"
    directory = root / "diagnostics"
    directory.mkdir(exist_ok=True)
    with (root / "review.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # The initial controller owns this lock through all eight 5,000-state chains.
        with (root / "controller.lock").open("a") as controller:
            fcntl.flock(controller, fcntl.LOCK_EX)
        end, prior = 5000, None
        while True:
            if not all((root / cohort / str(seed) / f"segment-{end-1000:08d}-{end:08d}" / "receipt.json").exists()
                       for cohort, seed, _ in JOBS):
                subprocess.run([sys.executable, "-Bu", str(HERE / "run_pilot.py"), "--through", str(end)],
                               cwd=HERE, env=ENV, check=True)
            path = directory / f"{end:08d}.json"
            if path.exists():
                result = json.loads(path.read_text())
            else:
                result = audit(end)
                save_new(path, json.dumps(result, indent=2, allow_nan=False) + "\n")
            if publish(result, prior, directory):
                print(f"All PA numerical screens passed at {end}. Freeze review pending.", flush=True)
                return
            print(f"PA numerical screens open at {end}. Continuing original chains.", flush=True)
            prior, end = result, end + 5000


if __name__ == "__main__":
    main()
