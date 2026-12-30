"""State ownership and current-wave dispatch for the five pilot states."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
import fcntl
import io
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from campaign import history, read
from protocol import HERE, P, decide, digest, schedule
from status import inventory

PILOTS=("NC","RI","AL","PA","TX")
HEADER=["state","districts","tier","protocol","status","steps","passing_statistics","statistics","legacy_evidence"]


def atomic_text(dest,text):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(mode="w",dir=dest.parent,delete=False) as tmp:
        tmp.write(text)
    os.replace(tmp.name,dest)


def report(runs, project, state, tier, end, message):
    project=Path(project)
    with (project/"national-protocol/pilot-report.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        buf=io.StringIO()
        table=project/"national-protocol/status.csv"
        if table.is_file():
            with table.open() as stream:
                reader=csv.DictReader(stream)
                fields=reader.fieldnames
                records=list(reader)
            for row in records:
                if row["state"]==state and row["tier"]==tier:
                    row["status"]=message
                    row["steps"]=end
                    audit=runs/P["version"]/state/tier/"audits"/f"{end:08d}"/"decision.json"
                    if audit.is_file():
                        decision=read(audit)
                        row["passing_statistics"]=decision["pass_count"]
                        if decision.get("proposal_protocol"):row["protocol"]=decision["proposal_protocol"]
            writer=csv.DictWriter(buf,fieldnames=fields)
            writer.writeheader();writer.writerows(records)
        else:
            writer=csv.writer(buf);writer.writerow(HEADER);writer.writerows(inventory(runs))
        atomic_text(table,buf.getvalue())
        marker=f"<!-- pilot-checkpoint {state} {tier} {end} -->"
        handoff=project/"HANDOFF.md"
        if marker not in handoff.read_text():
            with handoff.open("a") as out:out.write(f"\n{marker}\n\n{message}\n")


def stage_command(action,state,tier,data,runs,*more):
    return [sys.executable,"-B",str(HERE/"production_entry.py"),action,state,tier,str(data),str(runs),*map(str,more)]


def dispatch(state,data,runs,workers,project):
    tiers=[]
    for tier in ("baseline",):
        root=runs/P["version"]/state/tier
        checks=history(root)
        if checks:
            last,_=checks[-1]
            status,count,_=decide(checks)
            report(runs,project,state,tier,last,f"{state} {tier} at {last:,} steps per chain: {status}, {count}/12 statistics passing.")
            if status in ("frozen","stalled","did not converge"):continue
        tiers.append((tier,schedule()[len(checks)]))
    if not tiers:return False
    jobs=[(tier,end,c) for tier,end in tiers for c in range(P["chains"])
          if not (runs/P["version"]/state/tier/f"chain-{c}"/f"{end:08d}"/"receipt.json").exists()]
    def command(job):
        tier,end,c=job
        return stage_command("worker",state,tier,data,runs,"--chain",c,"--end",end)
    if platform.system()=="Darwin":
        from mac_sweep import guarded_workers
        guarded_workers([command(job) for job in jobs],workers,runs)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda job:subprocess.run(command(job),check=True),jobs))
    for tier,end in tiers:
        subprocess.run(stage_command("audit",state,tier,data,runs,"--end",end),check=True)
        leaf=runs/P["version"]/state/tier/"audits"/f"{end:08d}"
        r=read(leaf/"decision.json")
        rows=list(csv.DictReader((leaf/"diagnostics.csv").open()))
        declines=[row["metric"] for row in rows if row["ess_decline"]=="True"]
        report(runs,project,state,tier,end,f"{state} {tier} at {end:,} per chain: {r['status']}, {r['pass_count']}/12 statistics passing. ESS declines: {', '.join(declines) or 'none'}.")
    return True


def available(data,runs,queue,workers,project,machine):
    if not 1<=workers<=1000:raise ValueError("Invalid worker count")
    if machine=="mac":
        if platform.system()!="Darwin":raise ValueError("Mac dispatch requires Darwin")
        from state_capacity import OUT
        env=dict(os.environ,PEAK_INPUT_ROOT=str(data.resolve()),PEAK_RUN_ROOT=str(runs.resolve()),
                 PEAK_QUEUE_ROOT=str(queue.resolve()),PEAK_REPORT_ROOT=str(project.resolve()))
        for state in ("RI","NC","AL"):
            selection=OUT/state/'compact/selection.json'
            if selection.is_file() and read(selection).get('workers'):
                subprocess.run([sys.executable,str(HERE/'compact_dispatch.py'),'wave',state],env=env,check=True)
        return
    else:
        if platform.system()!="Linux" or platform.machine()!="x86_64" or not os.getenv("SLURM_JOB_ID"):
            raise ValueError("Explorer needs an allocated x86-64 compute node")
        receipt=read(queue/"explorer-replay.json")
        timing=read(queue/"explorer-timing.json")
        if (not receipt["valid_continuation"] or not receipt["platform"].startswith("Linux") or "x86_64" not in receipt["platform"] or
                receipt["release_sha256"]!=digest(HERE/"release.json") or
                "x86_64" not in timing["host"] or timing["release_at_start_sha256"]!=digest(HERE/"release.json") or
                timing["steps_timed"]<2000 or not timing["phases"]["proposal_and_feasibility"][0]):
            raise ValueError("Explorer replay/timing receipts incomplete")
        if workers>int(os.environ.get("SLURM_CPUS_PER_TASK","1")):raise ValueError("Worker count exceeds allocation")
    queue.mkdir(parents=True,exist_ok=True)
    for state in PILOTS:
        with (queue/(state+".lock")).open("a") as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:continue
            owner=queue/(state+".owner")
            if owner.exists() and owner.read_text().strip()!=machine:continue
            gate=subprocess.run(stage_command("gate",state,"baseline",data,runs),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
            if gate.returncode:
                atomic_text(queue/(state+".gate-error"),gate.stderr)
                continue
            if not owner.exists():atomic_text(owner,machine+"\n")
            power=None
            try:
                if machine=="mac":power=subprocess.Popen(["/usr/bin/caffeinate","-is","-w",str(os.getpid())])
                while dispatch(state,data,runs,workers,project):pass
            finally:
                if power is not None:power.terminate();power.wait()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("data","runs","queue","project"):parser.add_argument(name,type=Path)
    parser.add_argument("workers",type=int)
    parser.add_argument("machine",choices=["mac","explorer"])
    args=parser.parse_args()
    available(args.data,args.runs,args.queue,args.workers,args.project,args.machine)
