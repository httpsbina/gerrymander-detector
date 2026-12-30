"""Run independent refined-graph campaigns in validated, resumable segments."""

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys
import tempfile
import time

import pandas as pd

from prepare import HERE, ROOT, sha

RUNNER = HERE / "refined_runner.py"
POLICIES = ("baseline", "compactness", "counties")
COHORTS = {"previous": ("CONG_DIST_2021", (21391, 21392, 21393, 21394)),
           "new": ("CONG_DIST", (23331, 23332, 23333, 23334))}
ENV = {"PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1",
       "VECLIB_MAXIMUM_THREADS": "1", "MPLCONFIGDIR": str(HERE / "mpl")}


def clock():
    return datetime.now(timezone.utc).isoformat()


def pinned():
    receipt = json.loads((HERE / "kernel.json").read_text())
    for path, label in ((RUNNER, "runner_sha256"), (Path(receipt["candidate_path"]), "candidate_sha256"),
                        (ROOT / "src/chain/checkpoint_integrity.py", "checkpoint_code_sha256")):
        if sha(path) != receipt[label]:
            raise ValueError(f"Frozen campaign input differs: {path}")
    return receipt


def selected(policies=POLICIES):
    return [(policy, cohort, column, seeds[index]) for index in range(4)
            for cohort, (column, seeds) in COHORTS.items() for policy in policies]


def committed(chain):
    position, previous = 0, None
    if not chain.exists():
        return position, previous
    for folder in sorted(p for p in chain.iterdir() if p.name.startswith("segment-")):
        receipt = json.loads((folder / "segment.json").read_text())
        parent = None if previous is None else sha(previous)
        if (receipt["start"] != position or receipt["end"] <= position
                or receipt["parent_checkpoint_sha256"] != parent):
            raise ValueError(f"Incomplete committed lineage: {folder}")
        position = receipt["end"]
        previous = folder / receipt["terminal"]
        if sha(previous) != receipt["terminal_sha256"]:
            raise ValueError(f"Committed checkpoint differs: {previous}")
    return position, previous


def verify_segment(folder, start, end, seed, prefix, assignment, pin):
    traces = list((folder / "ensembles").glob("*.csv"))
    if len(traces) != 1:
        raise ValueError("Expected one completed trace")
    table = pd.read_csv(traces[0])
    if (table.step.tolist() != list(range(start, end)) or not (table.seed == seed).all()
            or table.max_abs_pop_dev.max() > .001 + 1e-10):
        raise ValueError("Invalid segment steps, chain identity or population")
    terminal = None
    for boundary in sorted({*range((start // 100 + 1) * 100, end + 1, 100), end}):
        terminal = folder / "checkpoints" / f"{prefix}_checkpoint_eps0p001_seed{seed}_next{boundary}.pkl"
        with terminal.open("rb") as stream:
            cp = pickle.load(stream)
        provenance = cp["provenance"]
        config = provenance["configuration"]
        if (cp["next_step"] != boundary or cp["seed"] != seed or cp["pythonhashseed"] != "0"
                or cp["plan_hash"] != table.plan_hash.iloc[boundary - start - 1]
                or any(provenance[k] != pin[k] for k in ("runner_sha256", "checkpoint_code_sha256"))
                or provenance["dataset_sha256"] != pin["candidate_sha256"]
                or (config["state"], config["assignment_col"], config["sample_every"]) != (prefix, assignment, 1)):
            raise ValueError(f"Checkpoint does not match its trace: {terminal}")
    return traces[0], terminal


def run_segment(campaign, job, steps, expected_start=None):
    pin = pinned()
    policy, cohort, assignment, seed = job
    prefix = f"tx_refined_{policy}"
    chain = campaign / policy / cohort / str(seed)
    chain.mkdir(parents=True, exist_ok=True)
    start, previous = committed(chain)
    if expected_start is not None and start != expected_start:
        raise ValueError(f"Unexpected segment start for {chain}")
    end = start + steps
    stage = Path(tempfile.mkdtemp(prefix=f"staging-{start:08d}-", dir=chain))
    log = stage / "launch.log"
    cmd = [sys.executable, "-u", str(RUNNER), "--state", prefix,
           "--dataset", pin["candidate_path"], "--layer", "precincts", "--assignment-col", assignment,
           "--population-col", "TOTPOP", "--dem-col", "G24PREDHAR", "--rep-col", "G24PRERTRU",
           "--steps", str(steps), "--epsilon", "0.001", "--node-repeats", "2", "--seed", str(seed),
           "--sample-every", "1", "--output-dir", str(stage / "ensembles"),
           "--checkpoint-dir", str(stage / "checkpoints")]
    if previous is not None:
        cmd += ["--resume-from", str(previous)]
    started = clock()
    t = time.monotonic()
    with log.open("xb") as stream:
        process = subprocess.Popen(cmd, cwd=ROOT, env={**os.environ, **ENV}, stdin=subprocess.DEVNULL,
                                   stdout=stream, stderr=subprocess.STDOUT)
        (stage / "launch.json").write_text(json.dumps(
            {"pid": process.pid, "parent_pid": os.getpid(), "argv": cmd, "cwd": str(ROOT),
             "environment": ENV, "started_utc": started}, indent=2) + "\n")
        status = process.wait()
    if status:
        raise RuntimeError(f"Worker exited {status}: {log}")
    trace, terminal = verify_segment(stage, start, end, seed, prefix, assignment, pin)
    prefix_text = "REFINED_POLICY_COUNTS "
    counters, = [ast.literal_eval(line[len(prefix_text):]) for line in log.read_text().splitlines()
                 if line.startswith(prefix_text)]
    if counters.get("valid_proposals") != steps - int(start == 0):
        raise ValueError("Transition counts differ from saved trace")
    receipt = {"start": start, "end": end, "timeline_id": [policy, cohort, seed],
               "trace": str(trace.relative_to(stage)), "trace_sha256": sha(trace),
               "terminal": str(terminal.relative_to(stage)), "terminal_sha256": sha(terminal),
               "parent_checkpoint_sha256": None if previous is None else sha(previous),
               "checkpoint_sha256": {str(p.relative_to(stage)): sha(p) for p in sorted((stage / "checkpoints").glob("*.pkl"))},
               "seconds_including_setup": time.monotonic() - t, "finished_utc": clock(), **counters}
    (stage / "segment.json").write_text(json.dumps(receipt, indent=2) + "\n")
    final = chain / f"segment-{start:08d}-{end:08d}"
    if final.exists():
        raise FileExistsError(final)
    stage.rename(final)
    print(f"{clock()} {policy}/{cohort}/{seed} committed through {end}", flush=True)


def compare_replay(whole, split, job):
    policy, cohort, _, seed = job
    a, b = (p / policy / cohort / str(seed) for p in (whole, split))
    def data(root):
        return pd.concat([pd.read_csv(f) for f in sorted(root.glob("segment-*/ensembles/*.csv"))],
                         ignore_index=True)
    pd.testing.assert_frame_equal(data(a), data(b), check_exact=True)
    for folder in (a, b):
        _, terminal = committed(folder)
        with terminal.open("rb") as f:
            if folder == a:
                expected = pickle.load(f)
            elif pickle.load(f) != expected:
                raise ValueError("Resume changed checkpoint assignment or RNG state")


def smoke(output, workers):
    output.mkdir()
    jobs = [j for j in selected() if j[3] == COHORTS[j[1]][1][0]]
    def replay(job):
        run_segment(output / "one_segment", job, 24)
        run_segment(output / "split_segments", job, 12)
        run_segment(output / "split_segments", job, 12)
        compare_replay(output / "one_segment", output / "split_segments", job)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(replay, jobs))
    (output / "verified.json").write_text(json.dumps({"verified_replays": len(jobs), "states": 24,
                                                       "kernel_sha256": sha(RUNNER)},indent=2)+"\n")


def campaign(output, workers):
    from diagnose import wave_audit
    smoke_receipt = json.loads((HERE / "smoke/verified.json").read_text())
    if smoke_receipt != {"verified_replays": 6, "states": 24, "kernel_sha256": sha(RUNNER)}:
        raise ValueError("Pinned runner has not passed replay checks")
    output.mkdir(exist_ok=True)
    with (output / "controller.lock").open("x") as lock:
        lock.write(f"{os.getpid()} {clock()}\n")
    try:
        jobs = selected()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for wave in range(5000, sys.maxsize, 5000):
                jobs = [j for j in jobs if not any(
                    json.loads(p.read_text())["numerical_screen_pass"]
                    for p in (output / "diagnostics" / j[0]).glob("*.json"))]
                if not jobs:
                    break
                while True:
                    pending = [(job, committed(output / job[0] / job[1] / str(job[3]))[0]) for job in jobs]
                    pending = [(job, start) for job, start in pending if start < wave]
                    if not pending:
                        break
                    def worker(item):
                        job, start = item
                        run_segment(output, job, min(1000, wave - start), expected_start=start)
                    list(pool.map(worker, pending))
                for policy in sorted({j[0] for j in jobs}):
                    if not (output / "diagnostics" / policy / f"{wave:08d}.json").exists():
                        wave_audit(output, policy, wave)
    finally:
        (output / "controller.lock").unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["smoke", "campaign"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.workers <= 8:
        raise ValueError("Use one through eight local workers")
    (smoke if args.mode == "smoke" else campaign)(args.output.resolve(), args.workers)


if __name__ == "__main__":
    main()
