"""Continue a screened specification to a matched research checkpoint."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from diagnose import wave_audit
from run import POLICIES, clock, committed, pinned, run_segment, selected


def extend(output, policy, passed_at, target, workers):
    pin = pinned()
    if not 0 < passed_at < target or passed_at % 5000 or target % 5000:
        raise ValueError("Pass and target must be ordered 5,000-state boundaries")
    diagnostics = output / "diagnostics" / policy
    passed = json.loads((diagnostics / f"{passed_at:08d}.json").read_text())
    if (passed["policy"], passed["state_count_per_chain"], passed["input_kernel_sha256"],
            passed["numerical_screen_pass"]) != (policy, passed_at, pin["runner_sha256"], True):
        raise ValueError("No matching official numerical pass for this specification")
    # The original controller prunes a passing specification before launching
    # the next wave. Require evidence that it has advanced or released its lock.
    if (output / "controller.lock").exists() and not any(
            committed(output / other / cohort / str(seed))[0] > passed_at
            for other, cohort, _, seed in selected() if other != policy):
        raise ValueError("The original controller has not advanced beyond the pass")
    lock = output / policy / "extension.lock"
    with lock.open("x") as file:
        file.write(f"{clock()} {passed_at} {target}\n")
    try:
        jobs = selected((policy,))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for wave in range(passed_at + 5000, target + 1, 5000):
                while True:
                    positions = [(job, committed(output / policy / job[1] / str(job[3]))[0])
                                 for job in jobs]
                    if any(not passed_at <= step <= target for _, step in positions):
                        raise ValueError("Chain is outside the authorized continuation interval")
                    pending = [(job, step) for job, step in positions if step < wave]
                    if not pending:
                        break

                    def advance(item):
                        job, step = item
                        run_segment(output, job, min(1000, wave - step), expected_start=step)

                    list(pool.map(advance, pending))
                if not (diagnostics / f"{wave:08d}.json").exists():
                    wave_audit(output, policy, wave)
    finally:
        lock.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("policy", choices=POLICIES)
    parser.add_argument("passed_at", type=int)
    parser.add_argument("target", type=int)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    args = parser.parse_args()
    extend(args.campaign.resolve(), args.policy, args.passed_at, args.target, args.workers)
