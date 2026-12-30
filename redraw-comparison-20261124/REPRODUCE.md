# Reproduction

Run from the PEAK folder. Use fresh destinations when repeating a step. The scripts read the archived checkpoints and the two checksummed sources in `inputs`. The current outputs were generated with the repository’s Python 3.12 science environment.

```sh
export PYTHONDONTWRITEBYTECODE=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1
vote_python=httpsbina/gerrymander-detector/.venv/science/bin/python
redraw=redraw-comparison-20261124
"$vote_python" "$redraw/historical.py" "$redraw/historical-replay"
"$vote_python" "$redraw/ensemble.py" --swing proportional "$redraw/proportional-replay"
"$vote_python" "$redraw/ensemble.py" --swing log_odds "$redraw/log-odds-replay"
"$vote_python" "$redraw/electoral_sensitivity.py" tx "$redraw/tx-sensitivity-replay"
"$vote_python" "$redraw/electoral_sensitivity.py" nc "$redraw/nc-sensitivity-replay"
"$vote_python" "$redraw/present.py" "$redraw/figures-replay"
"$vote_python" "$redraw/auxiliary.py" "$redraw/auxiliary-replay"
```

The ensemble and figure scripts read the canonical historical artifacts in this folder. Compare them with the historical replay before rerunning downstream. The auxiliary script verifies the historical, geographic, and rare-plan inputs before plotting.

```sh
"$vote_python" "$redraw/graph_preflight.py" "$redraw/graph-preflight-replay"
"$vote_python" "$redraw/block_parts.py" "$redraw/block-parts-replay"
"$vote_python" "$redraw/refined_candidate.py" "$redraw/refined-candidate-replay"
PYTHONHASHSEED=0 "$vote_python" "$redraw/constraint_pilot.py" "$redraw/constraint-pilot-replay"
```

The block-parts audit extracts one Census shapefile temporarily and checks the block intersections within multipart atoms. The candidate builder reads the checked canonical block-to-part receipt. A GeoPackage can carry format-level timestamps, so compare the reopened geometry, graph, and totals when regenerating the candidate. The pilot receipt records exact commands, runtime provenance in each terminal checkpoint, file hashes, and output locations. Use fresh trace and checkpoint directories for any repeat. The frozen production archives remain the source for the paper’s reference ranks. [Pilot receipt](pilot/verification.json)
