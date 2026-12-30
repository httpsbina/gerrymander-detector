"""Publish completed official refined-ensemble audits in the handoff."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
POLICIES = {"baseline": "Baseline", "compactness": "Compactness", "counties": "County splits"}
COHORTS = {"previous": "Previous-map starts", "new": "New-map starts", "Pooled": "Pooled"}
METRICS = {"dem_seats", "efficiency_gap", "cut_edges", "mean_median"} | {
    f"{contest}: {outcome}" for contest in ("President", "US Senate")
    for outcome in ("parity", "majority threshold", "largest continuous 1.5-point gain")
}


def collect(campaign, pin, wave=5000, policies=POLICIES, previous=None):
    previous = previous or {}
    rows = []
    for policy in policies:
        path = campaign / "diagnostics" / policy / f"{wave:08d}.json"
        payload = path.read_bytes()
        record = json.loads(payload)
        if (record["state_count_per_chain"], record["warmup"], record["policy"],
                record["input_kernel_sha256"], record["registered_freeze"]) != (
                wave, 500, policy, pin, False):
            raise ValueError(f"Unverified audit metadata: {path}")
        if set(record["cohort_metrics"]) != set(COHORTS):
            raise ValueError(f"Unexpected cohorts: {path}")
        subset = []
        for cohort in COHORTS:
            diagnostics = record["cohort_metrics"][cohort]
            if set(diagnostics) != METRICS:
                raise ValueError(f"Unexpected metrics: {path} / {cohort}")
            minimum = 800 if cohort == "Pooled" else 400
            for metric, values in diagnostics.items():
                rhat, bulk, tail = [values[k] for k in ("rank_split_rhat", "bulk_ess", "tail_ess")]
                passed = values["all_finite"] and all(x is not None for x in (rhat, bulk, tail)) and (
                    rhat < 1.01 and bulk >= minimum and tail >= minimum)
                if values["ess_screening_minimum"] != minimum or passed != (
                        values["all_finite"] and not values["screening_flags"]):
                    raise ValueError(f"Audit flags disagree with existing rules: {policy} / {cohort} / {metric}")
                row = {"state": "Texas", "specification": policy, "cohort": cohort, "metric": metric,
                               "r_hat": rhat, "bulk_ess": bulk, "tail_ess": tail, "ess_floor": minimum,
                               "change_since_last_check": "First formal check", "pass": passed,
                               "issues": " | ".join(values["issues"] + values["screening_flags"]),
                               "source_sha256": hashlib.sha256(payload).hexdigest()}
                if wave > 5000:
                    prior = previous[policy, cohort, metric]
                    deltas = {}
                    declines = []
                    for key, label in (("bulk_ess", "Bulk ESS"), ("tail_ess", "Tail ESS")):
                        before, after = prior[key], row[key]
                        delta = after - before if before is not None and after is not None else None
                        deltas[f"{key}_change"] = delta
                        if delta is not None and delta < 0:
                            declines.append(label)
                    row.update(deltas, ess_decline=" and ".join(declines))
                    row["change_since_last_check"] = f"Compared with {wave - 5000:,} states per chain"
                subset.append(row)
        if all(row["pass"] for row in subset) != record["numerical_screen_pass"]:
            raise ValueError(f"Policy result disagrees with cohort rows: {policy}")
        rows.extend(subset)
    return rows


def extreme(rows, key, operation, digits):
    values = [row[key] for row in rows if row[key] is not None]
    return f"{operation(values):.{digits}f}" if values else "Unavailable"


def section(rows, csv_path, campaign, project, continued, wave):
    lines = [
        f"## Refined Texas convergence at {wave:,} states per chain", "",
        f"The audit used eight equal {wave:,}-state chains per specification. "
        f"The 500-state warmup leaves {wave - 500:,} states per chain for the four primary metrics and "
        f"{(wave - 500) // 100:,} saved assignments per chain for the six electoral statistics. "
        "The existing thresholds require rank R-hat below 1.01 and bulk and tail ESS of at least "
        "400 within each starting cohort and 800 pooled. Nonfinite diagnostic rows fail.", "",
        "| Specification | Cohort | Highest finite R-hat | Lowest finite bulk ESS | Lowest finite tail ESS | Metrics passing |",
        "|---|---|---:|---:|---:|---:|",
    ]
    policies = {row["specification"] for row in rows}
    for policy, label in POLICIES.items():
        if policy not in policies:
            continue
        for cohort, name in COHORTS.items():
            matching = [row for row in rows if row["specification"] == policy and row["cohort"] == cohort]
            lines.append(f"| {label} | {name} | {extreme(matching, 'r_hat', max, 4)} | "
                         f"{extreme(matching, 'bulk_ess', min, 1)} | {extreme(matching, 'tail_ess', min, 1)} | "
                         f"{sum(row['pass'] for row in matching)}/{len(matching)} |")
    failed = [label for policy, label in POLICIES.items() if policy in policies
              if not all(r["pass"] for r in rows if r["specification"] == policy)]
    if wave == 5000:
        lines += ["", "This is the first formal refined audit, so ESS changes have no prior formal checkpoint."]
    else:
        declines = [row for row in rows if row["ess_decline"]]
        lines += ["", f"Compared with {wave - 5000:,} states, {len(declines)} of {len(rows)} metric rows "
                  "had a lower bulk or tail ESS. The full table identifies each decline and its size."]
        if declines:
            lines += ["", "<details>", "<summary>Metrics with ESS declines</summary>", "",
                      "| Specification | Cohort | Metric | Bulk ESS decrease | Tail ESS decrease |",
                      "|---|---|---|---:|---:|"]
            for row in declines:
                bulk = row["bulk_ess_change"]
                tail = row["tail_ess_change"]
                bulk_text = f"{bulk:+.4g}" if bulk is not None and bulk < 0 else "—"
                tail_text = f"{tail:+.4g}" if tail is not None and tail < 0 else "—"
                lines.append(f"| {POLICIES[row['specification']]} | {COHORTS[row['cohort']]} | "
                             f"{row['metric']} | {bulk_text} | {tail_text} |")
            lines += ["", "</details>"]
    passed = [label for policy, label in POLICIES.items() if policy in policies and label not in failed]
    if passed:
        lines += ["", f"Specifications passing the numerical screen at this wave are {', '.join(passed)}."]
    if failed:
        lines += ["", f"Specifications below threshold are {', '.join(failed)}. "
                  f"The controller schedules these lineages for the {wave + 5000:,}-state wave."]
        if continued:
            lines[-1] += " New worker launches were verified for every failing specification."
    artifacts = [("Full diagnostics by metric and cohort", csv_path)] + [
        (label, campaign / "diagnostics" / policy / f"{wave:08d}.json")
        for policy, label in POLICIES.items() if policy in policies
    ]
    lines += ["", " · ".join(f"[{label}]({path.relative_to(project)})" for label, path in artifacts), ""]
    return "\n".join(lines)


def publish(rows, campaign, wave, continued):
    project = HERE.parent
    table = HERE / f"diagnostics_{wave}.csv"
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    if table.exists():
        if table.read_text() != stream.getvalue():
            raise ValueError("Existing diagnostics export disagrees with official records")
    else:
        with table.open("x") as target:
            target.write(stream.getvalue())
    note = project / "HANDOFF.md"
    marker = f"## Refined Texas convergence at {wave:,} states per chain"
    if marker not in note.read_text():
        with note.open("a") as out:
            out.write("\n" + section(rows, table, campaign, project, continued, wave))
    print(f"Verified and exported {len(rows)} official diagnostic rows to {table}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--continuation-verified", action="store_true")
    parser.add_argument("--completed-waves", action="store_true")
    args = parser.parse_args()
    campaign = HERE / "campaign"
    pin = json.loads((HERE / "kernel.json").read_text())["runner_sha256"]
    wave = 5000
    policies = list(POLICIES)
    extended_through = {policy: 0 for policy in policies}
    for policy in policies:
        for receipt in (campaign / policy).glob("extension-*-*.json"):
            argv = json.loads(receipt.read_text())["argv"]
            index = next(i for i, arg in enumerate(argv) if Path(arg).name == "extend_passed.py")
            directory, recorded_policy, start, end = argv[index + 1:index + 5]
            if Path(directory).name != campaign.name or recorded_policy != policy or int(end) <= int(start):
                raise ValueError(f"Invalid continuation receipt: {receipt}")
            extended_through[policy] = max(extended_through[policy], int(end))
    previous = {}
    while policies and all((campaign / "diagnostics" / policy / f"{wave:08d}.json").is_file()
                           for policy in policies):
        try:
            rows = collect(campaign, pin, wave, policies, previous)
        except json.JSONDecodeError:
            if args.completed_waves:
                break  # The controller may still be writing this wave.
            raise
        publish(rows, campaign, wave, args.continuation_verified)
        if not args.completed_waves:
            return
        policies = [policy for policy in policies
                    if wave < extended_through[policy]
                    or any(not row["pass"] for row in rows if row["specification"] == policy)]
        previous = {(r["specification"], r["cohort"], r["metric"]): r for r in rows}
        wave += 5000


if __name__ == "__main__":
    main()
