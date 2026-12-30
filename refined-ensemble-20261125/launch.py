"""Detach the validated local controller and record its launch details."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from run import ENV, HERE, clock, pinned, selected


def main():
    pin = pinned()
    target = HERE / "campaign"
    target.mkdir()
    script = HERE / "run.py"
    command = [sys.executable, "-u", str(script), "campaign", str(target), "--workers", "4"]
    with (target / "controller.log").open("xb") as logfile:
        worker = subprocess.Popen(command, cwd=HERE, stdin=subprocess.DEVNULL, stdout=logfile,
                                  stderr=subprocess.STDOUT, start_new_session=True,
                                  env={**os.environ, **ENV})
    manifest = {"launched_utc": clock(), "pid": worker.pid, "cwd": str(HERE), "argv": command,
                "detached_session": True, "log": str(target / "controller.log"),
                "kernel_sha256": pin["runner_sha256"],
                "chains": [{"specification": p, "cohort": c, "start": a, "seed": s}
                           for p,c,a,s in selected()]}
    with (target / "launch.json").open("x") as f:
        json.dump(manifest,f,indent=2)
        f.write("\n")
    for _ in range(30):
        if worker.poll() is not None:
            raise RuntimeError(f"Controller exited {worker.returncode}. See {target / 'controller.log'}")
        if (target / "controller.lock").exists() and list(target.glob("*/*/*/staging-*/launch.json")):
            print(json.dumps(manifest, indent=2))
            return
        time.sleep(.5)
    print("Controller started. Worker readiness is still pending in the launch files.")


if __name__ == "__main__":
    main()
