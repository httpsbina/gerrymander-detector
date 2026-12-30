# Redraw comparison analysis plan

Written before scoring the previous maps. The earlier enacted-map comparisons motivated these exploratory outcomes. A held-out analysis will need a separate evaluation record.

## Fixed-vote comparison

- Compare PLANC2193 with PLANC2333 in Texas and C2023E with C2025E in North Carolina. Use the historical maps as comparators. Score all four from their 2020 Census block equivalencies.
- Use the already validated 2024 presidential and Senate inputs in Texas and presidential and governor inputs in North Carolina. Keep the same two-party turnout and modeled block allocation within each election. Apply identical proportional switching and block-level log-odds swings to each old, new, and reference plan.
- Report Democratic seats at 50% and the maximum seat gain in a 1.5-percentage-point interval as primary quantities. Report the statewide share required for a seat majority as a secondary quantity. Require a strict district majority. For a tied district at its tipping share, the Democratic seat begins immediately above that share.
- Use statewide shares from 40% through 60%. Retain the common half-point grid for comparison with the earlier results. Also compute continuous tipping thresholds for the historical and new maps and a continuous proportional-swing comparison for the saved reference maps. The log-odds reference grid gives majority-threshold brackets and grid-based window distributions.
- Compare gains of 1 and 2 percentage points as width checks. Track location ties. For a continuous gain window from v to v+w, count tipping shares in [v, v+w), with both endpoints inside the search range.
- Use the existing 500-state warmup and every subsequent saved 100-state checkpoint. Summarize by cohort and pooled. Check chain-level distributions, rank-based R-hat, bulk and tail ESS, Monte Carlo error, and rare matching draws. Retain censored majority thresholds beyond the comparison range and zero-event uncertainty in reporting.
- Identify overlapping old and new districts using 2020 block population. Trace the areas reassigned into the eight previously identified Texas districts by county and former district. Count blocks, population, and modeled votes as separate quantities.

## Sensitivity specifications

- Audit the number of simulation units split by either map and the resulting block-equivalency pieces. A refined-graph ensemble requires connected pieces, exact block and population coverage, a balanced and contiguous starting plan, and validation of the graph and sampler before production.
- Keep the registered ensemble as the reference. Compare compactness and county-split constraints separately on a common supported graph. Set bounds using documented criteria before calculating election outcomes. Define and validate any demographic representation constraints with the project’s subject-matter review. A second sampler requires an explicit target distribution and a record of any target, graph, or weighting differences.
- For a spatial sensitivity pilot, assign county-level log-odds deviations derived from the difference between the two existing election patterns. Center the deviations by the baseline’s turnout-weighted statewide average. Test the observed direction, its reverse, and half strength in each direction. Keep the same deviation field across maps and target shares and re-center the statewide share after perturbation. Summarize each scenario’s maximum before taking any average. This is a sensitivity panel from the same election year. Lock a separate specification before scoring a compatible held-out election.
- In North Carolina, cross the two partisan share patterns with each contest’s turnout pattern on the common block geography, then standardize statewide share. Report handling and coverage for blocks with turnout in one contest and zero in the other.

Evidence that would weaken the interpretation includes an unchanged or wider old-map threshold spread despite the redraw, a reference distribution that accommodates the new map’s maximum under defensible constraints, or a short-window jump that dissipates under spatial variation. Describe every result against its stated reference and leave dependent-draw counts as descriptive frequencies.
