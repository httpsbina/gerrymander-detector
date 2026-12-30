# National research snapshot · December 29, 2026

This is an interim research archive. The [readiness table](READINESS.md) separates completed comparisons from partial work. The [status table](status.csv) records the last audited step for each tier. Worker counts in the [progress map](figures/state-progress/US-progress.png) describe the time printed on that map.

- [State configurations](states/) and [historical methods](METHODS.md) describe the initial protocol. Production variants are preserved as source snapshots under [rollout-dec06](rollout-dec06/), including the [constrained design](rollout-dec06/surcharge-selection/reference-release/METHODS.md) and [population rules](rollout-dec06/population-release/METHODS.md). The [1.0.5 change](prospective/1.0.5/METHODS.md) documents pair reselection. Existing run directory names preserve their original lineage.
- [Audit records](pilot-runs/) contain aggregate diagnostics, decisions and freeze manifests. A freeze requires two consecutive passing checkpoints. An infeasible, stalled or capped tier does not count as a freeze.
- [Enacted-plan comparisons](enacted-results/) contain aggregate statistics and provenance. [Poster analysis](ncrc-2027/code/) is separate from the national queue. The January 3 snapshot is still pending.
- Earlier dated study folders and the North Carolina geographic freeze are historical analyses with different specifications. Do not pool them with national runs.

## Checking this archive

Run `python3 national-protocol/verify_snapshot.py` from the repository root with Python 3.12. The check verifies the diagnostic and result table hashes, the referenced freeze manifests and the state-tier inventory. It cannot verify unpublished draws or reconstruct the original chains.

For the protocol unit tests, install the [pinned dependencies](requirements.txt) in a separate environment and run `python -B -m unittest discover -s .` inside national-protocol. Run the pair-reselection tests separately inside prospective/1.0.5 with national-protocol on PYTHONPATH. Some integration tests and production scripts require the original external data layout. Release folders are snapshots of the working source, not independent Git histories.

Raw election archives, block-level inputs, operational credentials, live process files, chain traces, RNG checkpoints and unpublished writing stay outside this archive. Local paths and source identifiers in the records describe the research machine. The processed inputs and resume state must be provisioned separately. This checkout is not a restart package.
