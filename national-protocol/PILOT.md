# Five-state rollout

North Carolina, Pennsylvania and Texas are joined by Rhode Island (two districts) and Alabama (2026 redraw). All ten presidential inputs are pinned by the receipts under `pilot-inputs/STATE/`. The FEC workbooks provide independent statewide candidate totals. The merged block files retain the published precision, the block identifier and both years. Alabama’s numeric 2024 identifiers regain the leading state-code zero, validated against all 185,976 unique 2020 identifiers. A statewide mismatch prevents enrollment before the full geography and county checks. A negative difference is the number by which the sum of available block values falls below the certified count. Missing candidate fields stay missing.

[2020 FEC returns](https://www.fec.gov/documents/4228/federalelections2020.xlsx) · [2024 FEC returns](https://www.fec.gov/documents/5645/2024presgeresults.xlsx) · [RDH terms of use](https://redistrictingdatahub.org/terms-and-conditions/) · [Alabama plan certification](https://www.sos.alabama.gov/sites/default/files/2023_Congressional_Plan_CERTIFICATION_Jun_10_2026.pdf)

The underlying election archives were published by the Redistricting Data Hub. The national protocol uses the 2024 presidential and 2020 presidential contests. [TX catalog](https://redistrictingdatahub.org/state/texas/) · [NC catalog](https://redistrictingdatahub.org/state/north-carolina/) · [PA catalog](https://redistrictingdatahub.org/state/pennsylvania/) · [RI catalog](https://redistrictingdatahub.org/state/rhode-island/) · [AL catalog](https://redistrictingdatahub.org/state/alabama/)

## Mac execution

PA completed its terminal audit. Record five minutes of pressure and swap with zero project workers before calibration. A warning during that window halts benchmarking. Benchmark RI, NC and AL separately on their validated numeric bundles. Each worker maps the same read-only block support, silhouette distances, unit votes and geographic correction arrays, then computes its own statistics. Positive-length contacts contribute boundary corrections. Higher-order corrections account for overlaps and line remnants. Validate the assignments, acceptance, scores and RNG trajectory against the original engine before dispatch. Tests allow 1e-12 floating-point error for Polsby–Popper and require identical acceptance decisions. RI dispatches first and NC resumes its committed heads. The Texas 6/12/15 benchmark runs last on its labeled engineering fixture. Use 1,200-second timed windows, stagger loading through the first committed segment, add workers only during normal pressure and nonincreasing swap, and shed workers at warning. The disk reserve is 100 GB.

Reviewed national enrollment bundles go under `pilot-data/STATE/` with the full controls and geography described in README.md. The joined raw block files under `pilot-inputs/` are evidence for preparing these bundles. The pilot dispatcher calls the production gate before claiming a state.

## Explorer and the common queue

Run the x86-64 replay and a fresh benchmark on an allocated Explorer CPU node in the pinned Linux environment. Store the verified replay as `explorer-replay.json` and timing as `explorer-timing.json` in the queue directory. The queue rejects a mismatched build, architecture or missing Slurm allocation.

Both machines must see the same persistent POSIX queue, run storage and reports, with working cross-host file locks, atomic renames and identical input hashes. Once there is authenticated access, verify cross-host lock exclusion on that mount before enabling the second consumer. Migrate the Mac's existing owner files and runs together if the shared paths change. A state remains owned by the claiming platform for all tiers and checkpoint continuations. The release must also be tracked in Git for the freeze manifest. No ownership transfer is implied by a lost connection.

From an allocated Explorer node, run the following commands with the actual shared paths. The timing fixture requires the real Texas inputs in the documented project layout. The shared project directory contains HANDOFF.md and national-protocol/status.csv.

```sh
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
"$SCIENCE_PYTHON" -B replay_check.py "$QUEUE/explorer-replay.json"
"$SCIENCE_PYTHON" -B time_texas.py "$QUEUE/explorer-timing.json" --steps 3000
"$SCIENCE_PYTHON" -B pilot_queue.py "$DATA" "$RUNS" "$QUEUE" "$PROJECT" "$SLURM_CPUS_PER_TASK" explorer
```

The local controller can use a `pilot-locations.json` file containing the Mac-visible paths named `data`, `runs` and `queue`. Its default is local storage until Explorer is available. Every committed national audit updates the status inventory and adds an idempotent checkpoint note to the shared handoff. State owners use the existing chain and audit locks in addition to the state lock.

## Original statewide screen (1.0.1)

Differences are the block sum minus the FEC candidate count. A missing 2024 field is excluded from the available-value sum and independently fails the completeness check. Every state has a 2020 statewide discrepancy. These historical statewide differences are the input to the county review under 1.0.2. Run `pilot_review.py` for the current five-state review.

| State | 2020 Biden | 2020 Trump | 2024 Harris | 2024 Trump | Missing 2024 blocks per candidate |
|---|---:|---:|---:|---:|---:|
| [TX](pilot-inputs/TX/vote_gate.json) | +147.31 | +230.39 | -116.00 | -194.00 | 0 |
| [NC](pilot-inputs/NC/vote_gate.json) | +0.70 | -0.98 | -1,766.00 | -1,481.00 | 0 |
| [PA](pilot-inputs/PA/vote_gate.json) | +2,246.00 | +768.00 | 0 | 0 | 0 |
| [RI](pilot-inputs/RI/vote_gate.json) | -0.66 | +0.95 | -24.00 | -8.00 | 74 |
| [AL](pilot-inputs/AL/vote_gate.json) | +2.78 | -2.23 | 0 | +1.00 | 18 |

## Texas proposal profile and adoption

Tree draws consumed 71.42% of native proposal time, balanced-cut search 17.35%, the external population recheck 0.02%, and remaining work 11.22%. The 300-step profile averaged 45.83 trees per proposal. The pinned GerryChain code constructs a minimum spanning tree with Kruskal’s algorithm. The replacement uses SciPy sparse minimum spanning tree on the same edge weights and restores the original tree traversal order. Across two independent processes with the same seed, all 2,000 Texas proposal assignments and the final RNG state matched. The native proposals took 903.81 seconds and SciPy took 491.68 seconds. The proposal-only speedup was 1.84×. The Mac sweep will measure total worker throughput. Complete graph contiguity and population balance are checked at initialization, on restore, and before publishing each 100-state checkpoint. The compactness and county feasibility screens still run on each proposal. [Native profile](texas-proposal.json) · [Matched comparison](texas-tree-comparison.json) · [Mac replay](replay-macos-tree.json)

## December 5 county review under 1.0.2

The raw block totals for all 20 state–year–candidate combinations are within the 0.1% statewide limit. County comparisons use block GEOID for the geographic county. A separate source check uses reporting precinct identifiers to locate discrepancies.

| Pilot | Items still open |
|---|---|
| NC | In Bladen, Harris requires +512 (7.73% of the county canvass) and Trump +504 (5.02%). In Halifax, the corresponding changes are +406 (2.90%) and +181 (1.85%). In 2020 the unsorted precinct return summed across counties is two Trump votes below the FEC total. |
| PA | The historical VEST precinct release available March 28, 2025 already contains the entire +2,246 Biden and +768 Trump excess. The state’s 2020 precinct bulk file has a different discrepancy, −886 Biden and +1,646 Trump relative to certification. A certified county table is still needed. PA 2024 has no material county adjustment under this rule. |
| RI | The official returns for all 39 towns leave gaps of 1,276 Biden and 85 Trump in 2020, and 1,406 Harris and 115 Trump in 2024. The four federal reporting precincts account for each gap exactly. The source labels those precincts separately from the towns. County assignment requires independent evidence. All 74 blocks missing 2024 votes have zero Census residents. |
| TX | Official county canvass extracts for both elections remain unverified. The raw statewide differences alone cannot clear the county screen. |
| AL | The electoral screen clears all four candidates in 67 counties. All 18 blocks missing 2024 votes have zero Census residents. The production geographic bundle is still required. |

For Bladen, the sorted state file totals 6,172 Harris and 9,608 Trump. Precinct codes absent from the block file contribute 64 and 77 respectively. The remaining 448 and 427 votes are already absent from the sorted file relative to the unsorted county return. In Halifax, absent codes contribute 407 and 181, and the sorted Harris count is one higher than the unsorted count. RDH describes using privacy-adjusted sorted returns and unsorted returns. These figures locate the disagreement without inferring voter residence. [RDH precinct processing notes](https://redistrictingdatahub.org/wp-content/uploads/2025/09/readme_nc_2024_gen_prec.txt) · [Historical NCSBE returns](https://www.ncsbe.gov/results-data/election-results/historical-election-results-data)

The RI federal groups are separate from the small raw block shortfall. Zero filling the missing entries leaves the block sum unchanged. [2024 RI Board results](https://www.ri.gov/election/results/2024/general_election/data/) · [2020 RI Board results](https://www.ri.gov/election/results/2020/general_election/data/)

PA records the state and precinct sources separately. VEST release 45 predates RDH’s March 2025 extraction. The Department of State distinguishes its certified countywide returns from precinct data maintained by county officials. [VEST source](https://doi.org/10.7910/DVN/K7760H) · [PA election data](https://www.pa.gov/agencies/dos/resources/voting-and-elections-resources/voting-and-election-statistics/election-data)

Reproduce the review with the pinned science Python and `python -B pilot_review.py`. Restore public controls in `pilot-inputs/controls/` using the filenames, URLs and SHA-256 hashes in [the source manifest](control-transcriptions/source-manifest.json). Restore RDH raw archives using the earlier pilot instructions and rebuild staged inputs with `pilot_votes.py`. Each state’s `county_review.json` lists the source hashes, zero fills, review flags and individual production checks. `county_screen.csv` holds the candidate-specific county factors. Alabama’s adjusted block extract and per-block ledger are hashed in its receipt. No production geographic bundle was available for any pilot at this check.

### December 7 baseline-only operation

The Mac uses the pinned environment and keeps all eight chains. NC has priority through its 51,800-step confirmation. The RI and AL post-freeze continuations are paused. Their separate directories in `baseline-extensions/STATE` retain the frozen audit and all eight parent heads. The county-surcharge sensitivity runs in `rollout-dec06/county-surcharge-104`, independently of the production queue.

For native production workers use `production_entry.py` with the same arguments as the sealed campaign CLI. The operational start policy applies before the first draw. Each failed original start gets up to ten retries with distinct reproducible seeds and then one population-balanced `recursive_seed_part` attempt. A successful start must pass the population, contiguity and tier checks. New-chain receipts live in `chain-N/start-policy.json`. Both constrained tiers are held for all states.

Texas watches the pinned bundle and `pilot-inputs/TX/county_returns.csv` with its source receipt. The control schema uses county FIPS and candidate columns pres2020_D, pres2020_R, pres2024_D and pres2024_R. The full gate, matched replay and local capacity check precede dispatch. Raw source files requiring interpretation still require ingestion before enrollment.
