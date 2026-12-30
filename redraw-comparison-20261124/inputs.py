"""Read validated vote patterns and the old and new Census block assignments."""

import json
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT / "seat-gain-window-20261124"))
from scan import CAMPAIGN, ROOT, STATES, checked, sha
from paper.score_checkpoint_elections import election_fields

TX_OLD_SHA = "e9d64ac4333d3d927ba77e4c152ed54f5eda82f55d63b2689897a9295e34a073"
NAMES = {"tx": ("PLANC2193", "PLANC2333"), "nc": ("C2023E", "C2025E")}


def sources(state):
    cfg = STATES[state]
    prior = PROJECT / f"{state}-election-comparison-20261124/replay"
    report = json.loads(checked(prior / "results.json", cfg["report_sha"]).read_text())
    scores = pd.read_csv(checked(prior / "checkpoint_scores.csv", cfg["scores_sha"]),
                         dtype={cfg["cohort"]: str})
    hashes = report["input_sha256" if state == "tx" else "inputs_sha256"]
    manifest_path = CAMPAIGN / f"production/{cfg['milestone']}/primary/snapshot/manifest.json"
    manifest = json.loads(checked(ROOT / manifest_path, hashes[str(manifest_path)]).read_text())
    models = (report["election"]["models"] if state == "tx"
              else election_fields(report["election_input"]["statewide_votes"], "nc"))
    models = [m for m in models if m["office"] in cfg["headlines"]]
    return manifest, scores, hashes, models


def blocks(state, hashes, models):
    cfg = STATES[state]
    keys = ["GEOID20", "TOTPOP", "PRECINCTID", "DISTRICT_2025"]
    master = next(name for name in hashes if name.endswith("blocks_master.csv"))
    raw = next(name for name in hashes if name.endswith("_blocks_csv.zip"))
    if state == "nc":
        keys.append("DISTRICT_2023")
    geography = pd.read_csv(checked(ROOT / master, hashes[master]), usecols=keys,
                            dtype={"GEOID20": str, "PRECINCTID": str})
    if state == "tx":
        with ZipFile(checked(HERE / "inputs/planc2193_blk.zip", TX_OLD_SHA)) as archive:
            with archive.open("PLANC2193.csv") as stream:
                old = pd.read_csv(stream, dtype={"SCTBKEY": str}).rename(
                    columns={"SCTBKEY": "GEOID20", "DISTRICT": "DISTRICT_2023"})
        if len(old) != len(geography):
            raise ValueError("Texas historical block counts differ")
        geographic_count = len(geography)
        geography = geography.merge(old, on="GEOID20", validate="one_to_one")
        if len(geography) != geographic_count:
            raise ValueError("Missing Texas historical block assignments")
    columns = [column for m in models for column in m["columns"]]
    with ZipFile(checked(ROOT / raw, hashes[raw])) as archive:
        with archive.open(f"{state}_2024_gen_2020_blocks.csv") as stream:
            votes = pd.read_csv(stream, usecols=["GEOID20", *columns], dtype={"GEOID20": str})
    joined = geography.merge(votes, on="GEOID20", validate="one_to_one")
    if len(joined) != len(geography) or len(joined) != len(votes):
        raise ValueError("Historical vote-block joins are incomplete")
    counts = joined[columns].to_numpy()
    if (not np.isfinite(counts).all() or (counts < 0).any()
            or not np.array_equal(counts, counts.astype(np.int64))):
        raise ValueError("Invalid modeled block votes")
    for assignment in ("DISTRICT_2023", "DISTRICT_2025"):
        if set(joined[assignment]) != set(range(1, cfg["districts"] + 1)):
            raise ValueError("District assignments are incomplete")
    if state == "nc":
        precinct = joined.PRECINCTID.replace({"WAKE-:-01-07 & WAKE-:-01-07A": "WAKE-:-01-07"})
        unit = precinct + "|" + joined.DISTRICT_2023.astype(str).str.zfill(2)
        split = joined.groupby(unit).DISTRICT_2025.transform("nunique") > 1
        unit.loc[split] += "|25-" + joined.loc[split, "DISTRICT_2025"].astype(str).str.zfill(2)
    else:
        unit = joined.PRECINCTID
    joined["UNIT"] = unit
    joined["COUNTY_FIPS"] = joined.GEOID20.str[:5]
    return joined, counts.astype(np.int64).reshape(len(joined), len(models), 2)
