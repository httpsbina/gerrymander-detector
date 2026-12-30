"""Verify both refined-graph smoke-test checkpoints against their recorded traces."""

import json
from pathlib import Path
import pickle

from gerrychain import Graph
import geopandas as gpd
import networkx as nx
import pandas as pd

from inputs import HERE, ROOT, checked, sha
from paper.validate_checkpoint_elections import assignment_hash


def main():
    output = HERE / "pilot/verification.json"
    data = HERE / "refined_candidate"
    provenance = json.loads((data / "provenance.json").read_text())
    path = checked(data / "refined_tx_parts.gpkg", provenance["candidate_sha256"])
    frame = gpd.read_file(path, layer="precincts")
    graph = Graph.from_geodataframe(frame, adjacency="rook")
    runner = ROOT / "src/chain/run_ensemble.py"
    results = []
    for folder, seed, assignment in [("previous", 21391, "CONG_DIST_2021"), ("new", 23331, "CONG_DIST")]:
        root = HERE / "pilot" / folder
        name = f"tx_refined_pilot_{folder}"
        trace_path, = (root / "ensembles").glob("*.csv")
        checkpoint_path, = (root / "checkpoints").glob("*.pkl")
        table = pd.read_csv(trace_path)
        trace = table.iloc[-1]
        with checkpoint_path.open("rb") as stream:
            checkpoint = pickle.load(stream)
        dataset = checkpoint["provenance"]
        if (dataset["dataset_sha256"] != provenance["candidate_sha256"] or dataset["runner_sha256"] != sha(runner)
                or checkpoint["seed"] != seed or trace.seed != seed or checkpoint["next_step"] != 100
                or table.step.tolist() != list(range(100)) or table.max_abs_pop_dev.max() > .001
                or checkpoint["plan_hash"] != trace.plan_hash
                or assignment_hash(checkpoint["assignment"], graph.edges) != trace.plan_hash):
            raise ValueError("Refined-graph pilot continuity verification failed")
        draws = pd.Series(checkpoint["assignment"], name="district")
        if draws.index.tolist() != frame.index.tolist():
            draws = draws.reindex(frame.index)
        if draws.isna().any() or draws.nunique() != 38:
            raise ValueError("Pilot assignment coverage differs")
        if not all(nx.is_connected(graph.subgraph(group.index)) for _, group in draws.groupby(draws)):
            raise ValueError("Noncontiguous pilot checkpoint")
        args = [".venv/science/bin/python", "src/chain/run_ensemble.py", "--state", name,
                "--dataset", str(path), "--layer", "precincts", "--assignment-col", assignment,
                "--population-col", "TOTPOP", "--dem-col", "G24PREDHAR", "--rep-col", "G24PRERTRU",
                "--steps", "100", "--epsilon", "0.001", "--node-repeats", "2", "--seed", str(seed),
                "--sample-every", "1", "--output-dir", str(trace_path.parent),
                "--checkpoint-dir", str(checkpoint_path.parent)]
        results.append({"start": folder, "seed": seed, "steps": len(table),
                        "unique_plans": int(table.plan_hash.nunique()),
                        "max_population_deviation": float(table.max_abs_pop_dev.max()),
                        "terminal_plan_hash": trace.plan_hash, "command_arguments": args,
                        "working_directory": str(ROOT),
                        "inputs_and_outputs_sha256": {str(p): sha(p) for p in (
                            path, runner, trace_path, checkpoint_path, root / "launch.log")},
                        "log": str(root / "launch.log"), "hardware_process_status": "Finished"})
    report = {"status": "Both smoke tests passed", "scope": "100 states per start; no convergence inference",
              "environment": {"PYTHONHASHSEED": "0", "OPENBLAS_NUM_THREADS": "1",
                              "VECLIB_MAXIMUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"},
              "runs": results, "scorer_sha256": sha(__file__)}
    with output.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
