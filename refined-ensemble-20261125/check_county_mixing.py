"""Measure county-cap occupancy and proposal holds on a completed matched wave."""

import argparse
import hashlib
from itertools import combinations
import json
from pathlib import Path
import pickle

import geopandas as gpd
import numpy as np
import pandas as pd

from diagnose import WARMUP
from run import HERE, POLICIES, pinned, selected, sha


def trace_chain(campaign, job, wave, nodes, county_codes, county_count, cap):
    policy, cohort, _, seed = job
    chain = campaign / policy / cohort / str(seed)
    masks, segment_rows, receipt_hashes = [], [], {}
    previous_checkpoint = previous_plan = None
    position = 0
    for folder in sorted(chain.glob("segment-*")):
        if position == wave:
            break
        receipt_file = folder / "segment.json"
        raw = receipt_file.read_bytes()
        receipt = json.loads(raw)
        end = receipt["end"]
        if (receipt["timeline_id"] != [policy, cohort, seed] or receipt["start"] != position
                or not position < end <= wave
                or receipt["parent_checkpoint_sha256"] != previous_checkpoint):
            raise ValueError(f"Invalid chain segment at {folder}")
        receipt_hashes[str(receipt_file.relative_to(campaign))] = hashlib.sha256(raw).hexdigest()
        trace = folder / receipt["trace"]
        if sha(trace) != receipt["trace_sha256"]:
            raise ValueError(f"Trace checksum mismatch at {trace}")
        hashes = pd.read_csv(trace, usecols=["step", "plan_hash"]).set_index("step")["plan_hash"]
        if hashes.index.tolist() != list(range(position, end)):
            raise ValueError(f"Invalid trace coverage at {trace}")
        holds = int(hashes.eq(hashes.shift()).sum()) + int(hashes.iloc[0] == previous_plan)
        proposals = receipt["valid_proposals"]
        rejections = receipt.get("policy_rejections", 0)
        if proposals != len(hashes) - int(position == 0) or not 0 <= rejections <= holds <= proposals:
            raise ValueError(f"Invalid proposal or hold counts at {folder}")
        segment_rows.append({"end_step": end, "proposals": proposals, "rejections": rejections,
                             "same_plan_transitions": holds, "distinct_plans": hashes.nunique()})
        previous_plan = hashes.iloc[-1]
        for name, digest in sorted(receipt["checkpoint_sha256"].items()):
            path = folder / name
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError(f"Checkpoint checksum mismatch at {path}")
            checkpoint = pickle.loads(raw)
            step = checkpoint["next_step"] - 1
            if checkpoint["seed"] != seed or hashes.loc[step] != checkpoint["plan_hash"]:
                raise ValueError(f"Checkpoint identity mismatch at {path}")
            if step < WARMUP:
                continue
            assignment = checkpoint["assignment"]
            labels = np.fromiter((int(assignment[node]) for node in nodes), dtype=int, count=len(nodes))
            low = np.full(county_count, 39)
            high = np.zeros(county_count, dtype=int)
            np.minimum.at(low, county_codes, labels)
            np.maximum.at(high, county_codes, labels)
            mask = low != high
            if policy == "counties" and mask.sum() > cap:
                raise ValueError(f"County constraint violated at {path}")
            masks.append((step, mask))
        if receipt["checkpoint_sha256"][receipt["terminal"]] != receipt["terminal_sha256"]:
            raise ValueError(f"Terminal checkpoint digest mismatch at {folder}")
        previous_checkpoint = receipt["terminal_sha256"]
        position = end
    masks.sort(key=lambda item: item[0])
    if position != wave or [step for step, _ in masks] != list(range(WARMUP + 99, wave, 100)):
        raise ValueError(f"Incomplete matched wave at {chain}")
    return np.stack([mask for _, mask in masks]), segment_rows, receipt_hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wave", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    campaign = HERE / "campaign"
    pin = pinned()
    cap = pin["county_cap"]
    audits = {}
    for policy in POLICIES:
        path = campaign / "diagnostics" / policy / f"{args.wave:08d}.json"
        if json.loads(path.read_text())["state_count_per_chain"] != args.wave:
            raise ValueError(f"Wrong diagnostic wave at {path}")
        audits[policy] = sha(path)
    region = gpd.read_file(pin["candidate_path"], layer="precincts", ignore_geometry=True,
                           columns=["TOTPOP", "COUNTY_FIPS"])
    populated = region.loc[region.TOTPOP > 0, "COUNTY_FIPS"]
    counties, county_codes = np.unique(populated.to_numpy(), return_inverse=True)
    results = {"wave": args.wave, "county_cap": cap, "warmup": WARMUP,
               "candidate_sha256": pin["candidate_sha256"], "official_diagnostic_sha256": audits,
               "segments": {}, "chains": [], "split_frequencies": [], "profile_distances": []}
    for job in selected():
        policy, cohort, _, seed = job
        masks, segments, hashes = trace_chain(campaign, job, args.wave, populated.index.to_numpy(),
                                               county_codes, len(counties), cap)
        results["segments"].update(hashes)
        start = len(masks) // 2
        counts = masks.sum(axis=1)
        totals = {key: sum(row[key] for row in segments)
                  for key in ("proposals", "rejections", "same_plan_transitions")}
        results["chains"].append({
            "policy": policy, "cohort": cohort, "seed": seed, **totals,
            "policy_rejection_rate": totals["rejections"] / totals["proposals"],
            "same_plan_rate": totals["same_plan_transitions"] / totals["proposals"],
            "assignment_count": len(counts), "county_count_min": int(counts.min()),
            "county_count_median": float(np.median(counts)), "county_count_max": int(counts.max()),
            "fraction_at_cap": float(np.mean(counts == cap)),
            "fraction_at_cap_first_half": float(np.mean(counts[:start] == cap)),
            "fraction_at_cap_second_half": float(np.mean(counts[start:] == cap)),
            "adjacent_archived_split_set_changes": int(np.any(masks[1:] != masks[:-1], axis=1).sum()),
            "segments": segments,
        })
        results["split_frequencies"].append(
            {"policy": policy, "cohort": cohort, "seed": seed,
             "fractions": dict(zip(counties.tolist(), masks.mean(axis=0).tolist()))})
    for policy in POLICIES:
        profiles = [row for row in results["split_frequencies"] if row["policy"] == policy]
        for first, second in combinations(profiles, 2):
            distance = sum(abs(first["fractions"][code] - second["fractions"][code]) for code in counties)
            results["profile_distances"].append({
                "policy": policy, "seeds": [first["seed"], second["seed"]],
                "same_cohort": first["cohort"] == second["cohort"],
                "summed_absolute_frequency_difference": float(distance),
            })
    with args.output.open("x") as stream:
        json.dump(results, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
