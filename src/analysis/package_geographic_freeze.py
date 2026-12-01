"""Package a reproduced continuation while preserving the prior paper freeze."""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from src.analysis.freeze_baseline import ROOT
from src.chain.benchmark_baselines import checkpoint_path
from src.chain.checkpoint_integrity import file_sha256


def read(path):
    return json.loads(path.read_text())


def write(path, values):
    with path.open("x") as stream:
        json.dump(values, stream, indent=2, allow_nan=False)
        stream.write("\n")


def relative(path):
    return str(path.resolve().relative_to(ROOT))


def record(path, checksums, expected=None):
    actual = file_sha256(path)
    if expected is not None and expected != actual:
        raise ValueError(f"Checksum mismatch: {path}")
    checksums[relative(path)] = actual


def pin_checkpoints(definitions, wave, checksums):
    for cohort, definition in definitions.items():
        target = wave["experiments"][cohort]
        original = wave["original_experiments"][cohort]
        received, = target["platform_transitions"]
        receipt = ROOT / received["path"]
        record(receipt, checksums, received["sha256"])
        chains = {entry["seed"]: entry for entry in read(receipt)["chains"]}
        for seed in definition["seeds"]:
            chain = chains[seed]
            boundary = chain["first_new_segment_step"]
            if (not chain["assignment_and_rng_preserved"] or boundary != chain["last_source_step"] + 1
                    or chain["target_provenance"] != target["expected_checkpoint_provenance"][str(seed)]):
                raise ValueError(f"Invalid transition: {cohort}/{seed}")
            for step in range(100, definition["steps"] + 1, 100):
                history = original if step < boundary else target
                checkpoint_dir = (ROOT / history["input_dir"]).parent / "checkpoints"
                record(checkpoint_path(checkpoint_dir, definition, seed, step), checksums)


def package(primary, replay, wave_path, archive, paper, cache, previous_tag, destination, registry_path):
    freeze = read(primary / "freeze_manifest.json")
    precision = read(replay / "precision_stability.json")
    if not all(precision.get(key) for key in ("geographic_diagnostics_and_windows_byte_identical",
                                              "geographic_trace_pixels_identical")):
        raise ValueError("Expected completed geographic reproduction")
    if set(freeze["steps_per_chain"].values()) != {precision["steps_per_chain"]}:
        raise ValueError("Primary and geographic freeze lengths differ")
    if precision["input_sha256"].get(freeze["manifest"]) != freeze["checksums"][freeze["manifest"]]:
        raise ValueError("Primary and geographic reproductions use different snapshots")
    state = freeze["state"]
    registry = read(ROOT / "configs/paper_freezes.json")
    previous = ROOT / registry[state]
    old = read(previous)
    if old["state"] != state or precision["steps_per_chain"] <= max(old["steps_per_chain"].values()):
        raise ValueError("Expected a later freeze for the registered state")
    tagged = subprocess.check_output(["git", "show", f"{previous_tag}:{relative(previous)}"], cwd=ROOT)
    if hashlib.sha256(tagged).hexdigest() != file_sha256(previous):
        raise ValueError("Previous tag does not contain the registered freeze")
    for name, expected in old["checksums"].items():
        if file_sha256(ROOT / name) != expected:
            raise ValueError(f"Prior freeze checksum mismatch: {name}")
    checksums = freeze["checksums"]
    for name, expected in checksums.items():
        if file_sha256(ROOT / name) != expected:
            raise ValueError(f"Primary freeze checksum mismatch: {name}")
    record(Path(__file__), checksums)
    for name, expected in precision["input_sha256"].items():
        record(ROOT / name, checksums, expected)
    record(wave_path, checksums, precision["input_sha256"][relative(wave_path)])
    sidecar = archive.with_suffix(archive.suffix + ".sha256")
    record(archive, checksums, sidecar.read_text().split()[0])
    record(sidecar, checksums)
    record(archive.parent / "verification.json", checksums)
    pin_checkpoints(read(ROOT / freeze["manifest"])["experiments"], read(wave_path), checksums)
    figures = ROOT / freeze["figures_dir"]
    for prefix in (relative(primary) + "/", relative(figures) + "/"):
        for name in tuple(checksums):
            if name.startswith(prefix):
                del checksums[name]
    freeze["figures_dir"] = relative(destination / "primary_figures")
    bundle_geo = destination / "geographic"
    geo_files = ("geographic_diagnostics.json", "precision_stability.json",
                 "geographic_traces.png", "window_stability.csv")
    freeze["geographic"] = {name: relative(bundle_geo / name) for name in geo_files}
    freeze["geographic"]["reproduce"] = relative(destination / "verify_geographic.py")
    freeze["supersedes_for_paper"] = {
        "tag": previous_tag, "manifest": relative(previous), "manifest_sha256": file_sha256(previous)}
    freeze["provenance"] = relative(destination / "provenance.json")
    required_cache = [cache / "inventory.json", *sorted(cache.glob("*_atoms.gpkg")),
                      *sorted(cache.glob("*_edges.npz")), *sorted(cache.glob("*_points.npz"))]
    paper_inputs = required_cache + [
        paper / name for name in ("paper/geographic_continue.py", "paper/geographic_clustering.py",
                                  "paper/geographic_geometry.py", "paper/geographic_refinement.py",
                                  "paper/compactness_mechanisms.py", "paper/parallel_analysis.py",
                                  "paper/review_precision.py",
                                  "paper/reviews/parallel-comparison-20261118/paired_presidential.csv",
                                  "paper/reviews/compactness-mechanisms-20261109/scores.csv")]
    if destination.exists() or registry_path.exists():
        raise FileExistsError("Refusing an existing bundle or candidate registry")
    with TemporaryDirectory(dir=destination.parent, prefix=".geographic-freeze-") as temporary:
        folder = Path(temporary) / "bundle"
        (folder / "primary_figures").mkdir(parents=True)
        (folder / "geographic").mkdir()
        shutil.copyfile(primary / "results.json", folder / "results.json")
        shutil.copyfile(paper / "paper/verify_geographic_freeze.py", folder / "verify_geographic.py")
        for name in geo_files:
            shutil.copyfile(replay / name, folder / "geographic" / name)
        figure_manifest = read(figures / "figure_manifest.json")
        for row in figure_manifest["figures"]:
            source = ROOT / row["path"]
            record(source, {}, row["sha256"])
            shutil.copyfile(source, folder / "primary_figures" / source.name)
            row["path"] = relative(destination / "primary_figures" / source.name)
        write(folder / "primary_figures/figure_manifest.json", figure_manifest)
        write(folder / "provenance.json", {
            "scope": "Numerical and geographic diagnostics on the archived continuation",
            "runtime": sys.version,
            "versions": {name: version(name) for name in
                         ("arviz", "gerrychain", "geopandas", "matplotlib", "numpy", "pandas", "Pillow")},
            "paper_source_commit": subprocess.check_output(
                ["git", "-C", str(paper), "rev-parse", "HEAD"], text=True).strip(),
            "paper_input_sha256": {str(path.relative_to(paper)): file_sha256(path) for path in paper_inputs},
            "previous_frozen_files_verified": len(old["checksums"]),
            "wave_manifest": relative(wave_path),
            "archive": relative(archive),
            "measurement_cache": str(cache.relative_to(paper)),
            "limitations": freeze["limitations"],
        })
        for path in folder.rglob("*"):
            if path.is_file():
                checksums[relative(destination / path.relative_to(folder))] = file_sha256(path)
        freeze["checksums"] = dict(sorted(checksums.items()))
        write(folder / "freeze_manifest.json", freeze)
        if destination.exists():
            raise FileExistsError(destination)
        folder.rename(destination)
    registry[state] = relative(destination / "freeze_manifest.json")
    write(registry_path, registry)
    return freeze


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("primary", "replay", "wave", "archive", "paper-source", "measurement-cache",
                 "destination", "candidate-registry"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--previous-tag", required=True)
    args = parser.parse_args()
    freeze = package(args.primary.resolve(), args.replay.resolve(), args.wave.resolve(),
                     args.archive.resolve(), args.paper_source.resolve(), args.measurement_cache.resolve(),
                     args.previous_tag, args.destination.resolve(), args.candidate_registry.resolve())
    print(f"Packaged {freeze['state']} with {len(freeze['checksums'])} checksummed files.")


if __name__ == "__main__":
    main()
