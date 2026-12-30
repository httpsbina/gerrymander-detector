# National congressional protocol 1.0.2

The [methods section](METHODS.md) defines the estimand, decision rule, precedence, and December 17 scope. The [status table](status.csv) has 132 rows. The state JSONs are enrollment specifications. Named NC/TX/PA references come from the local project. Other configs resolve `@current` and `@prior_if_redrawn` against an independently reviewed official plan inventory. A blank edge list requires positive verification alongside that inventory.

[Five-state Mac and Explorer workflow, input flags and queue](PILOT.md)

## Input contract

Supply one directory per state under a data root. All unit IDs are unique strings. Geometry has a declared CRS. Keep original source archives and credit their providers. The consistent bundle layout removes the need to modify the runner for a new state.

| File | Required contents |
|---|---|
| State-configured units GeoPackage | Layer `units`, polygon geometry, `unit_id`, nonnegative integer `population`, configured county field, complete named reference assignments |
| `rook.csv` | Unique undirected physical rook-adjacency pairs in columns `left,right`. Supply zero-population units. Manual edges appear only in the state config; document the supporting bridge, island route or precision correction. |
| `points.gpkg` | Layer `points`, unique `point_id`, matching `unit_id`, block-point geometry, integer `population`. Point weights must reproduce each unit. |
| `controls.json` | State, `pl94_resident_total`, `congressional_population_total`, `population_basis`, four independent certified candidate totals, `reference_plans_current_first` (assignment column names), Boolean `mid_decade_redraw`, `verified_manual_edges`, `files` mapping relative filenames to SHA-256, and `sources` entries for `census`, `pres2020`, `pres2024`, `county_returns`, `resident_blocks`, `block_votes`, `plan_history` and `topology`, each identifying a local source file and official/source URL. Include dated plan identifiers and source-specific candidate aggregation in the referenced evidence. |

The state config's `population_source` selects `PL94_171_2020`, `official_prison_adjusted`, or defers selection to the reviewed congressional inventory. Controls must resolve a concrete basis. The pinned census extract has columns `state,P1_001N` and dataset identifier `2020_PL94_171_P1_total`. An adjusted bundle also supplies `pl94_population` per unit and a pinned official congressional adjustment extract keyed by `unit_id,adjusted_population`. NJ's commission identifies an adjusted congressional file. [NJ commission](https://www.njredistrictingcommission.org/infoanddata.asp)

The certified county extract contains a string county ID and four integer candidate totals. The raw block extract has columns `block,unit_id,county,population,pres2024_D,pres2024_R,pres2020_D,pres2020_R`. Supply a separately pinned PL resident block roster with columns `block,population`. Use the same block and county identifiers across extracts. Missing votes receive zero only on verified zero-resident blocks. Each county–candidate factor is certified votes divided by allocated votes. Zero support for a positive target blocks enrollment. Review uses the signed raw-to-certified gap before scaling. Thresholds use certified totals as denominators and strict inequalities. County and state totals must agree after calibration within 0.000001 vote absolute. The gate records factors and a compressed, hashed ledger of every changed block. Workers aggregate calibrated fractional votes to the units before scoring.

The gate checks the machine-readable controls. Source preparation must independently transcribe or extract those controls and review them against the cited originals. Hashing a return supplied by an analyst does not authenticate it. State-specific legal review belongs with the source inventory. Missing 2020 coverage and incomplete contemporary plan history block enrollment.

## Active pilot operations

The December 7 baseline-only service and the prospective start rule are documented in [PILOT.md](PILOT.md). Start the Mac service with the pinned interpreter and `mac_pilot_controller.py`. Native production jobs use `production_entry.py`. The sealed campaign and original Slurm array below reproduce the earlier protocol.

## Sealed protocol operations

Keep the code, version seal, dependency pins and state config together in the project Git checkout. A freeze requires the working source to match that commit. Use Python 3.12.16 and the exact versions in [requirements.txt](requirements.txt). Explorer may need a Linux wheelhouse for this historical environment. Establish Linux package availability and valid cross-process continuation on a fixture before initiating the small-state tranche. Production performance, account, storage and scheduler limits still require Explorer validation.

From this directory, set `SCIENCE_PYTHON` to the pinned absolute Python path and set `PYTHONHASHSEED=0`, `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`. These are individual entry points:

```sh
"$SCIENCE_PYTHON" -B campaign.py gate PA baseline "$DATA" "$RUNS"
"$SCIENCE_PYTHON" -B slurm_plan.py "$DATA" "$RUNS" --max-districts 2
"$SCIENCE_PYTHON" -B status.py "$RUNS" > status-new.csv
"$SCIENCE_PYTHON" -B -m unittest discover -s . -v
```

The Slurm planner only prints commands for the next eligible wave. It validates the input before displaying a state. In deployment, the array worker rechecks the gate, acquires a chain lock, verifies parent and file hashes, and resumes from the last committed 100-state segment. The dependent audit requires all eight chains at the scheduled boundary. The dependent audit schedules the next wave only when the decision is running or awaiting confirmation. Stalled, capped and frozen tiers schedule no successors. Increase the district-count ceiling after reviewing the small-state tranche. Keep the data root and output root on shared storage with working POSIX locks and atomic renames. Cluster account, partition, time and memory are site-specific submission parameters.

The standard output tree is `RUNS/1.0.2/STATE/TIER/`. Immutable segment receipts link back to the first seed and reference assignment. The audit CSV contains one row per statistic. A passing confirmation publishes the freeze manifest in the same atomic directory as its decision. The status builder reads the checkpoint CSV sequence starting at the first scheduled look. Each tier has its own status. For cap and stall outcomes, use the per-chain report in the terminal audit directory.

Legacy diagnoses at [TX 180,000](legacy/TX-180000/review.json) and [PA 25,000](legacy/PA-25000/review.json) use the production elections and sampling cadence of those campaigns. The gzipped files are per-chain traces, with missing entries at steps where the legacy design only archived every hundredth map. The leave-one-out table tests influence descriptively without dropping a chain. Reproduce to fresh paths with `legacy_stall.py TX 180000 OUTPUT` or `legacy_stall.py PA 25000 OUTPUT` in the PEAK workspace.

## Linux restart acceptance

Run `PYTHONHASHSEED=0 "$SCIENCE_PYTHON" -B replay_check.py replay-linux.json` on the target image. The fixture runs 200 states uninterrupted and 100 + 100 in fresh Python processes. The test verifies the seed and dataset identity, parent hashes, immutability of the committed prefix, restoration of a valid RNG state, contiguous steps, complete assignments, connected balanced districts and recomputed statistics for every draw. It reports path equality independently. The required outcome is valid continuation. A result from another OS records only that host's behavior.

The local Linux ARM64 container passed all ten protocol tests and the replay acceptance test. The image used the official Python 3.12.16 slim base pinned at `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` and installed the release requirements. The reproducible recipe is [replay.Dockerfile](replay.Dockerfile). The fixture ran with one CPU, 2 GiB, networking disabled, and the study directory copied into the container. Both observations below concern the archived incremental-scoring build. The current spanning-tree build has a separate [macOS replay receipt](replay-macos-tree.json) and requires a fresh Explorer replay. Repeat the replay in the intended Explorer environment when access is granted. [Linux receipt](replay-linux-arm64.json) · [macOS receipt](replay-macos-incremental.json)

To repeat the local container test from this directory:

```sh
docker build -f replay.Dockerfile -t peak-replay:1.0.2 .
docker run --rm --network=none --cpus=1 --memory=2g peak-replay:1.0.2 > replay-local.json
```

## Texas compute measurement

The earlier 200-step pilot combined startup and sampling. Use the steady-state measurements and scenario assumptions in the [compute note](COMPUTE.md) for planning. Reproduce the incremental measurement with `time_texas.py OUTPUT --steps 3000` and the full-scoring comparison with `time_texas.py OUTPUT --reference --steps 2000`, using the pinned interpreter, `PYTHONHASHSEED=0` and one BLAS thread. Each command includes 100 additional warm-up states and writes a new timing file. The two commands operate only on temporary engineering chains. [Benchmark](time_texas.py) · [Scenario calculator](price_campaign.py)
