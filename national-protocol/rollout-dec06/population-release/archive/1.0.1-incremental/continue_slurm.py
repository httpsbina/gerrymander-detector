"""Submit a successor wave only after its predecessor has been audited on Explorer."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys

from campaign import history
from protocol import HERE, P, decide, schedule


def main():
    state,tier,data,runs,flag,previous = sys.argv[1:]
    if flag != "--end" or not os.environ.get("SLURM_JOB_ID"):
        raise ValueError("Expected a completed Slurm audit")
    root=Path(runs)/P["version"]/state/tier
    with (root/"dispatch.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        checks=history(root)
        if not checks or checks[-1][0]!=int(previous) or decide(checks)[0] not in ("running","awaiting confirmation"):
            return
        end=schedule()[len(checks)]
        args=[state,tier,data,runs,"--end",str(end)]
        script=str(HERE/"array.sh")
        # Record each submission separately so an audit submission retry can reuse the worker job.
        for action in ("worker","audit"):
            receipt=root/f"slurm-{end}-{action}.id"
            if receipt.exists():continue
            if action=="worker":
                flags=[f"--array=0-{P['chains']-1}"]
            else:
                job=(root/f"slurm-{end}-worker.id").read_text().strip().split(";")[0]
                flags=[f"--dependency=afterok:{job}"]
            job=subprocess.check_output(["sbatch","--parsable",*flags,script,action,*args],text=True).strip()
            with receipt.open("x") as f:f.write(job+"\n")


if __name__=="__main__":main()
