# National congressional protocol 1.0.0

The [methods section](METHODS.md) defines the estimand, decision rule, precedence, and December 17 scope. The [status table](status.csv) has 132 rows. The state JSONs are enrollment specifications. Named NC/TX/PA references come from the local project. Other configs resolve `@current` and `@prior_if_redrawn` against an independently reviewed official plan inventory. A blank edge list requires positive verification alongside that inventory.

## Input contract

Supply one directory per state under a data root. All unit IDs are unique strings. Geometry has a declared CRS. Keep original source archives and credit their providers. The consistent bundle layout removes the need to modify the runner for a new state.

| File | Required contents |
|---|---|
| State-configured units GeoPackage | Layer `units`, polygon geometry, `unit_id`, nonnegative integer `population`, configured county field, complete named reference assignments, integer `pres2024_D`, `pres2024_R`, `pres2020_D`, `pres2020_R` |
| `rook.csv` | Unique undirected physical rook-adjacency pairs in columns `left,right`. Supply zero-population units. Manual edges appear only in the state config; document the supporting bridge, island route or precision correction. |
| `points.gpkg` | Layer `points`, unique `point_id`, matching `unit_id`, block-point geometry, integer `population`. Point weights must reproduce each unit. |
| `controls.json` | State, Census resident population, four independent certified candidate totals, `reference_plans_current_first` (assignment column names), Boolean `mid_decade_redraw`, `verified_manual_edges`, `files` mapping relative filenames to SHA-256, and `sources` entries for `census`, `pres2020`, `pres2024`, `plan_history` and `topology`, each identifying a local source file and official/source URL. Include dated plan identifiers and source-specific candidate aggregation in the referenced evidence. |

The gate checks the machine-readable controls. Source preparation must independently transcribe or extract those controls and review them against the cited originals. Hashing a return supplied by an analyst does not authenticate it. State-specific legal review belongs with the source inventory. Missing 2020 coverage and incomplete contemporary plan history block enrollment.

## Operation after the paper deadline

Keep the code, version seal, dependency pins and state config together in the project Git checkout. A freeze requires the working source to match that commit. Use Python 3.12.16 and the exact versions in [requirements.txt](requirements.txt). Explorer may need a Linux wheelhouse for this historical environment. Establish Linux package availability and byte-equivalent restart on a fixture before initiating the small-state tranche. Production performance, account, storage and scheduler limits still require Explorer validation.

From this directory, set `SCIENCE_PYTHON` to the pinned absolute Python path and set `PYTHONHASHSEED=0`, `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`. These are individual entry points:

```sh
"$SCIENCE_PYTHON" -B campaign.py gate PA baseline "$DATA" "$RUNS"
"$SCIENCE_PYTHON" -B slurm_plan.py "$DATA" "$RUNS" --max-districts 2
"$SCIENCE_PYTHON" -B status.py "$RUNS" > status-new.csv
"$SCIENCE_PYTHON" -B -m unittest discover -s . -v
```

The Slurm planner only prints commands for the next eligible wave. It validates the input before displaying a state. In deployment, the array worker rechecks the gate, acquires a chain lock, verifies parent and file hashes, and resumes from the last committed 100-state segment. The dependent audit requires all eight chains at the scheduled boundary. The dependent audit schedules the next wave only when the decision is running or awaiting confirmation. Stalled, capped and frozen tiers schedule no successors. Increase the district-count ceiling after reviewing the small-state tranche. Keep the data root and output root on shared storage with working POSIX locks and atomic renames. Cluster account, partition, time and memory are site-specific submission parameters.

The standard output tree is `RUNS/1.0.0/STATE/TIER/`. Immutable segment receipts link back to the first seed and reference assignment. The audit CSV contains one row per statistic. A passing confirmation publishes the freeze manifest in the same atomic directory as its decision. The status builder reads the checkpoint CSV sequence starting at the first scheduled look. Each tier has its own status. For cap and stall outcomes, use the per-chain report in the terminal audit directory.

Legacy diagnoses at [TX 180,000](legacy/TX-180000/review.json) and [PA 25,000](legacy/PA-25000/review.json) use the production elections and sampling cadence of those campaigns. The gzipped files are per-chain traces, with missing entries at steps where the legacy design only archived every hundredth map. The leave-one-out table tests influence descriptively without dropping a chain. Reproduce to fresh paths with `legacy_stall.py TX 180000 OUTPUT` or `legacy_stall.py PA 25000 OUTPUT` in the PEAK workspace.
