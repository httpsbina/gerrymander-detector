"""Generate a pinned variant of the native ReCom runner for the refined study."""

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
ROOT = PROJECT / "httpsbina/gerrymander-detector"
SOURCE = ROOT / "src/chain/run_ensemble.py"
PIN = "592903bb4604e1fc7deb8e9a7e2adb36790ac2ceeca82681ff5d1a675865da2c"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def replace_once(source, original, replacement):
    if source.count(original) != 1:
        raise ValueError(f"Runner anchor mismatch: {original[:60]}")
    return source.replace(original, replacement)


def main():
    runner = HERE / "refined_runner.py"
    receipt = HERE / "kernel.json"
    if runner.exists() or receipt.exists():
        raise FileExistsError("Pinned study kernel already exists")
    if sha(SOURCE) != PIN:
        raise ValueError("Native runner differs from the tested source")
    source_dir = PROJECT / "redraw-comparison-20261124"
    candidate = source_dir / "refined_candidate/refined_tx_parts.gpkg"
    meta = json.loads((source_dir / "refined_candidate/provenance.json").read_text())
    pilot = json.loads((source_dir / "constraint_pilot/provenance.json").read_text())
    if sha(candidate) != meta["candidate_sha256"] or pilot["candidate_sha256"] != meta["candidate_sha256"]:
        raise ValueError("Refined candidate differs from both validation receipts")
    text = SOURCE.read_text()
    begin = text.index("ROOT = os.path.abspath(")
    end = text.index("sys.path.insert(0, ROOT)", begin)
    text = text[:begin] + f"ROOT = {str(ROOT)!r}\n" + text[end:]
    insert = f"""
from collections import Counter
import numpy as np
from gerrychain.metrics import polsby_popper

# Intentionally fixed for the separate refined graph study.
policies = {{
    "tx_refined_baseline": "baseline",
    "tx_refined_compactness": "compactness",
    "tx_refined_counties": "counties",
}}
policy = policies[args.state]
compactness_floor = {pilot["mean_polsby_popper_floor"]!r}
county_cap = {pilot["split_county_cap"]!r}
populated = sorted(node for node in graph if graph.nodes[node]["TOTPOP"] > 0)
county_keys = sorted({{graph.nodes[node]["COUNTY_FIPS"] for node in populated}})
county_index = {{code: i for i, code in enumerate(county_keys)}}
county_codes = np.array([county_index[graph.nodes[node]["COUNTY_FIPS"]] for node in populated])
counts = Counter()


def split_count(partition):
    labels = np.fromiter((int(partition.assignment[node]) for node in populated), dtype=int)
    largest = np.zeros(len(county_keys), dtype=int)
    smallest = np.full(len(county_keys), 39, dtype=int)
    np.maximum.at(largest, county_codes, labels)
    np.minimum.at(smallest, county_codes, labels)
    return int((largest != smallest).sum())


def policy_test(partition):
    if policy == "baseline":
        return True
    if policy == "counties":
        return split_count(partition) <= county_cap
    compactness = float(np.mean(list(polsby_popper(partition).values())))
    if not np.isfinite(compactness):
        raise ValueError("Nonfinite compactness")
    return compactness >= compactness_floor - 1e-12


def accepts(partition):
    counts["valid_proposals"] += 1
    result = policy_test(partition)
    counts["policy_rejections"] += int(not result)
    return result


if not policy_test(initial):
    raise ValueError("Starting or resumed partition fails the pinned policy")

"""
    text = replace_once(text, "chain = MarkovChain(", insert + "chain = MarkovChain(")
    text = replace_once(text, "    accept=always_accept,", "    accept=accepts,")
    # Register after construction so an incomplete segment keeps a failure log only.
    text = replace_once(text, 'print("\\nrunning chain...")', '''import atexit
atexit.register(lambda: print("REFINED_POLICY_COUNTS", dict(counts), flush=True))
print("\\nrunning chain...")''')
    compile(text, str(runner), "exec")
    runner.write_text(text)
    receipt.write_text(json.dumps({
        "native_runner_sha256": PIN, "runner_sha256": sha(runner),
        "checkpoint_code_sha256": sha(ROOT / "src/chain/checkpoint_integrity.py"),
        "candidate_path": str(candidate), "candidate_sha256": sha(candidate),
        "mean_polsby_popper_floor": pilot["mean_polsby_popper_floor"],
        "county_cap": pilot["split_county_cap"],
        "policy": "Apply the optional screen as a hold after a population-balanced contiguous proposal. "
                  "Hold states remain in the trace. Baseline uses native accept-all behavior on the refined graph.",
    }, indent=2) + "\n")


if __name__ == "__main__":
    main()
