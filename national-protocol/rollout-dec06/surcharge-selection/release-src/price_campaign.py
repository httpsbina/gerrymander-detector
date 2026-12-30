"""Price explicit planning scenarios using the measured Texas worker CPU rate."""
import argparse
import json
from pathlib import Path

from protocol import P, schedule


def confirmed(first_pass):
    marks = schedule()
    i = next(i for i, n in enumerate(marks) if n >= first_pass)
    return marks[i + 1]


def workloads():
    n = len(list((Path(__file__).parent / "states").glob("*.json")))
    tiers = len(P["tiers"])
    chains = P["chains"]
    early_stall = [m for m in schedule() if m >= P["stall_min_steps"]][1]
    # Explicit planning assumptions for 44 states, replace with tranche data when available.
    baseline = [(32, confirmed(45000)), (8, confirmed(75000)), (4, confirmed(400000))]
    compact = [(44, confirmed(115000))]
    county = [(22, early_stall), (22, confirmed(115000))]
    assert all(sum(count for count, _ in group) == n for group in (baseline, compact, county))
    return {
        "Early scenario": n*chains*(confirmed(45000)*2 + early_stall),
        "Planning case": chains*sum(count*steps for group in (baseline,compact,county) for count,steps in group),
        "Slow scenario": n*chains*(confirmed(400000) + 2*confirmed(115000)),
        "Protocol cap": n*tiers*chains*P["step_cap"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timing", type=Path)
    receipt = json.loads(parser.parse_args().timing.read_text())
    phases = ("proposal_and_feasibility","scoring","logging","commit")
    cpu_per_step = sum(receipt["phases"][p][1] for p in phases) / receipt["steps_timed"]
    print("| Scenario | Chain steps | Texas-equivalent worker CPU-hours |")
    print("|---|---:|---:|")
    for label, steps in workloads().items():
        print(f"| {label} | {steps:,} | {steps*cpu_per_step/3600:,.0f} |")


if __name__ == "__main__":
    main()
