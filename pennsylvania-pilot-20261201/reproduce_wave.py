"""Replay a PA audit from immutable segments in isolation, rebuilding every geographic score."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from preflight import HERE, sha
from run_pilot import ENV


def replay(end, saved, output):
    stage = output.parent
    archived = json.loads(saved.read_text())
    if archived["states_per_chain"] != end:
        raise ValueError("Checkpoint boundary differs from requested replay")
    for relative, digest in archived["measurement_sources"].items():
        if sha(HERE.parent / relative) != digest:
            raise ValueError(f"Archived measurement source differs: {relative}")
    with TemporaryDirectory(dir=stage) as name:
        project = Path(name)
        pilot = project / HERE.name
        pilot.mkdir()
        for entry in HERE.parent.iterdir():
            if entry.is_dir() and entry != HERE and not entry.name.startswith("."):
                (project / entry.name).symlink_to(entry, target_is_directory=True)
        for name in ("audit_wave.py", "preflight.py", "run_pilot.py", "score_enacted.py", "measure_geography.py",
                     "pa_runner.py", "preflight.json", "enacted-geography.json"):
            shutil.copy2(HERE / name, pilot / name)
        for name in ("inputs", "run-inputs", "validated-topology"):
            (pilot / name).symlink_to(HERE / name, target_is_directory=True)
        (pilot / "campaign").mkdir()
        for cohort in ("enacted", "dispersed"):
            (pilot / "campaign" / cohort).symlink_to(HERE / "campaign" / cohort, target_is_directory=True)
        result = project / "replay.json"
        subprocess.run([sys.executable, "-B", str(pilot / "audit_wave.py"), str(end), str(result)],
                       cwd=pilot, env={**ENV, "MPLCONFIGDIR": str(project / "mpl")}, check=True)
        if result.read_bytes() != saved.read_bytes():
            raise ValueError("Independent audit differs from archived audit")
        receipt = {"states_per_chain": end, "recomputed_audit_sha256": sha(result), "official_audit_sha256": sha(saved),
                   "replay_script_sha256": sha(Path(__file__)), "empty_geographic_cache_at_start": True,
                   "source_segments": "Original committed checksummed chain segments; sampling RNG was tested separately"}
        with output.open("x") as f:
            json.dump(receipt, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("end", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    replay(args.end, HERE / "campaign/diagnostics" / f"{args.end:08d}.json", args.output)
