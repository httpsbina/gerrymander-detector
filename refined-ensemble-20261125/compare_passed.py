"""Rank the two enacted Texas maps under each fully passing refined reference."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import pandas as pd

from diagnose import check_chain, diagnostics, ELECTIONS, rational_tips
from historical import count_window
from prepare import HERE, PROJECT, sha
from run import COHORTS, pinned

sys.path.insert(0, str(PROJECT / "paired-paper-freeze-20261201"))
from build import rank_summary

METRICS = {"parity": "parity_seats", "majority threshold": "majority_tipping_pct",
           "largest continuous 1.5-point gain": "continuous_maximum_1_5"}


def enacted_scores(frame, official):
    scores = {}
    for plan, column in (("PLANC2193", "CONG_DIST_2021"), ("PLANC2333", "CONG_DIST")):
        for contest, fields in ELECTIONS.items():
            counts = frame.groupby(column)[list(fields)].sum()
            if list(counts.index.astype(int)) != list(range(1,39)):
                raise ValueError(f"Incomplete enacted assignment for {plan}")
            dem, rep = counts.to_numpy().T
            tips = rational_tips(dem, rep, dem.sum(), rep.sum())
            values = [sum(t < Fraction(1,2) for t in tips), 100 * float(sorted(tips)[19]),
                      count_window(tips, 1.5)[0]]
            for (name, key), value in zip(METRICS.items(), values):
                frozen = official[contest]["cohorts"]["Pooled"][key]["maps"][plan]["value"]
                np.testing.assert_allclose(value, frozen, atol=1e-12, rtol=0)
                scores[contest, name, plan] = value
    return scores


def compare(policy, end, output):
    source = HERE / "campaign/diagnostics" / policy / f"{end:08d}.json"
    record = json.loads(source.read_text())
    if not record["numerical_screen_pass"] or record["state_count_per_chain"] != end:
        raise ValueError("Reference requires a complete passing audit")
    pin = pinned()
    paired = PROJECT / "paired-paper-freeze-20261201/results/tx/results.json"
    manifest = json.loads((paired.parent.parent / "manifest.json").read_text())
    if sha(paired) != manifest["output_sha256"]["tx/results.json"]:
        raise ValueError("Paired release checksum differs")
    frozen = json.loads(paired.read_text())["electoral"]
    fields = [col for cols in ELECTIONS.values() for col in cols]
    frame = gpd.read_file(pin["candidate_path"], layer="precincts", ignore_geometry=True)
    weights = frame[fields].to_numpy(dtype=np.int64)
    enacted = enacted_scores(frame, frozen)
    chains = {group: [check_chain(HERE / "campaign" / policy / group / str(seed), end, weights)[1]
                      for seed in seeds] for group, (_, seeds) in COHORTS.items()}
    chains["Pooled"] = [chain for group in COHORTS for chain in chains[group]]
    rows = []
    for group, draws in chains.items():
        for contest in ELECTIONS:
            for name, key in METRICS.items():
                label = f"{contest}: {name}"
                samples = np.stack([chain[label] for chain in draws])
                original = record["cohort_metrics"][group][label]
                replay = diagnostics(samples)
                for stat in ("rank_split_rhat", "bulk_ess", "tail_ess"):
                    np.testing.assert_allclose(replay[stat], original[stat], atol=1e-10, rtol=0)
                for plan in ("PLANC2193", "PLANC2333"):
                    value = enacted[contest, name, plan]
                    ranks = rank_summary(samples, value)
                    upper = rank_summary(-samples, -value)
                    rows.append({"policy": policy, "states_per_chain": end, "cohort": group,
                                 "contest": contest, "metric": key, "map": plan, "draws": samples.size,
                                 **ranks, "at_or_above_fraction": upper["at_or_below_fraction"],
                                 "upper_rank_mcse": upper["rank_mcse"],
                                 "upper_rank_mcse_status": upper["rank_mcse_status"]})
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "result"
        stage.mkdir()
        pd.DataFrame(rows).to_csv(stage / "ranks.csv", index=False)
        evidence = {"policy": policy, "states_per_chain": end, "diagnostic_sha256": sha(source),
                    "paired_release_sha256": sha(paired), "input_pins": pin, "script_sha256": sha(Path(__file__)),
                    "rank_table_sha256": sha(stage / "ranks.csv")}
        (stage / "provenance.json").write_text(json.dumps(evidence, indent=2) + "\n")
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", choices=("baseline", "compactness", "counties"))
    parser.add_argument("end", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.policy, args.end, args.output)
