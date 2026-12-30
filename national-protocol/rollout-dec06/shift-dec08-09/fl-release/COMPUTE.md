# Compute planning for protocol 1.0.1

The campaign comprises 44 states, three tiers and eight chains per state and tier. The unit of work below is one recorded chain state. Each job uses one CPU. Expected wall time on a cluster also depends on scheduling, concurrency and shared storage.

The next account action is faculty sponsorship and membership in a PI-owned storage space. The researcher requested a send-ready message. [Sponsorship email](explorer-sponsorship.eml) · [Northeastern access instructions](https://rc.northeastern.edu/getting-access/) · [Faculty contact](https://www.khoury.northeastern.edu/people/eric-gerber/)

## What the Texas benchmark measures

Both fixtures use the same Texas seed, 38 districts, 10,228 units and 668,757 block population points. Both run the production baseline proposal, feasibility check, twelve statistics, trace, plan and checkpoint writes. Texas 2024 Senate votes occupy the second contest slot for timing. We exclude 100 warm-up states, including initialization, from each uninterrupted timing. The full scorer evaluates the entire assignment. The incremental scorer refreshes the changed districts, then recomputes statewide summaries. In particular, points in every district can acquire a new nearest alternative district for the silhouette. The compactness calculation subtracts shared boundaries from the sum of polygon perimeters and unions overlapping polygons before accounting for their exterior boundaries. The compactness tier retains its original full-union feasibility check.

The profile separates proposal and feasibility, scoring, trace logging, and segment commits. Commit time includes hashing and publishing each 100-state segment. Input loading and restart costs are reported separately. All timings are for a single Mac baseline worker in the presence of the higher-priority PA pilot. The national data-gate review, eight-chain audits, archive storage, queue delays and the compactness and county tiers require separate Explorer measurements.

## Planning assumptions

The campaign has too few completed legacy ensembles to fit a distribution of national stopping times. The following planning case uses explicit counts that can be replaced after the first Explorer tranche.

| Historical or modeled first pass | First eligible national check | Confirmation or stall |
|---|---:|---:|
| NC baseline at 45,000 | 51,800 | 77,700 |
| TX refined baseline at 75,000 | 77,700 | 116,600 |
| TX refined compactness at 115,000 | 116,600 | 174,900 |
| TX paper ensemble at 400,000 | 590,400 | 885,600 |
| Same sub-floor projected ESS at both earliest eligible checks | 51,800 | 77,700 |

The planning case assigns 32 baseline ensembles the NC stopping time, eight the refined TX baseline time, and four the TX paper time. It assigns all 44 compactness ensembles the refined TX compactness time. Of 44 county ensembles, half stall at the earliest eligible pair and half confirm at the compactness time. The early scenario gives baseline and compactness the NC time and every county ensemble the early stall. The slow scenario gives every baseline the TX paper time and both other tiers the TX compactness time. Actual county stalls may occur later or never. The cap counts every chain running all one million steps.

## Cold restart

An independent process resumed an immutable copy of an 800-state engineering prefix and completed its next 100-state segment. From process launch, it reached its first proposal in 39.55 s and logged draw 801 at 49.54 s. Interpreter startup and imports took 1.60 s, input preparation 37.94 s, prefix verification and RNG/assignment restoration 0.014 s, the next proposal 0.080 s, first scoring with cold geometry caches 9.91 s, and trace writing under 0.001 s. Prefix verification cost grows with the number and size of prior segments. This is a cold process with host filesystem caches available. The earlier 200-state experiment timed two calls inside one interpreter with inputs already loaded. [Cold restart receipt](texas-cold-restart.json) · [Fresh-process measurement](time_restart.py)

## Measured steady state

| Phase | Full scorer wall ms/step | Incremental wall ms/step | Incremental CPU ms/step |
|---|---:|---:|---:|
| Proposal and feasibility | 450.646 | 482.846 | 479.361 |
| Scoring | 529.774 | 7.002 | 6.883 |
| Trace and delta logging | 0.111 | 0.102 | 0.097 |
| Segment commit | 0.023 | 0.021 | 0.017 |
| **Total** | **980.553** | **489.971** | **486.357** |

The full scorer averaged 0.9702 CPU s/step over 2,000 timed draws. The incremental scorer averaged 0.4864 CPU s/step over 3,000. Its throughput was 7,347 steps per wall hour. Across the identical interval from states 101 through 2,000, the ratio of elapsed times between checkpoint commits was **2.12×**. This comparison uses one seed. Proposal difficulty changes along a chain.

Across 2,000 matched draws, every assignment delta and every electoral value agreed. The maximum absolute discrepancy in a geographic value was 6.4e-14. The independent full scorer also checked three saved maps spanning the 3,100-state optimized fixture. The optimized process verified and loaded its 3,100-state prefix in 0.037 s with inputs already in memory. The Texas file contains 10,228 polygon units. The final scorer also handles mixed geometry collections by full union, separately exercised on the Linux and macOS fixtures.

[Full profile](texas-profile-reference.json) · [Incremental profile](texas-profile-incremental.json) · [Matched interval](texas-matched-wall.json) · [Score comparison](texas-score-parity.json)

## Worker CPU-hours at the Texas baseline rate

| Scenario | Chain steps | Texas-equivalent CPU-hours |
|---|---:|---:|
| Early scenario | 82,051,200 | 11,085 |
| Planning case | 161,715,200 | 21,848 |
| Slow scenario | 434,860,800 | 58,749 |
| Protocol cap | 1,056,000,000 | 142,665 |

The step cap is a hard bound on chain length. Its CPU-hour conversion is conditional on the measured rate. The planning case is a working budget for comparing designs. Explorer throughput, representative tier costs and actual stopping times from the early tranche will determine the allocation request. These worker totals exclude cold-start overhead and pooled audits. [Scenario calculator](price_campaign.py)


## December 5 planning update

The matched SciPy trial cut proposal time from 903.81 to 491.68 seconds over 2,000 proposals. Applying that ratio to the proposal component of the previous full-worker measurement gives approximately 0.268 CPU-seconds per state and 12,000 CPU-hours for the 161,715,200-step planning case. At sustained aggregate throughput equivalent to 12–15 such cores, that is roughly five to six weeks before audit, startup and storage overhead. This extrapolation uses Texas baseline costs. The December 14 sweep measures aggregate steps per hour and memory headroom on the Mac. No new sampler benchmark was run during the county review.
