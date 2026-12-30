"""Observe committed PA diagnostics, then run the authorized Mac sweep and gated queue."""
import csv
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from pilot_queue import report

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parent
PA=PROJECT/"pennsylvania-pilot-20261201/campaign"
RUNS=HERE/"pilot-runs"
DATA=HERE/"pilot-data"
QUEUE=HERE/"pilot-queue"


def refresh_pa(processed):
    for diag in sorted((PA/"diagnostics").glob("[0-9]*.csv")):
        step=int(diag.stem)
        if step<=25000 or step in processed:continue
        receipt=diag.with_suffix(".json")
        if not receipt.exists():continue
        rows=list(csv.DictReader(diag.open()))
        if len(rows)!=48:continue
        passed=sum(row["passed"]=="True" for row in rows)
        declines=[f"{r['cohort']}/{r['metric']} ({r['ess_declines']})" for r in rows if r["ess_declines"]]
        report(RUNS,PROJECT,"PA","legacy",step,
               f"PA transfer pilot at {step:,} per chain passed {passed}/48. ESS declines: {', '.join(declines) or 'none'}. [Full diagnostic table]({diag.relative_to(PROJECT)})")
        processed.add(step)


def main():
    with (HERE/"mac-pilot-controller.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        power=subprocess.Popen(["/usr/bin/caffeinate","-is","-w",str(os.getpid())])
        try:
            subprocess.run([sys.executable,"-B",str(HERE/"mac_sweep.py"),str(HERE/"mac-sweep")],check=True)
        finally:power.terminate();power.wait()
        choice=json.loads((HERE/"mac-sweep/selection.json").read_text())["workers"]
        if choice is None:
            report(RUNS,PROJECT,"TX","engineering-sweep",0,"No measured worker count completed the timed window at normal kernel memory pressure. Pilot dispatch is paused.")
            return
        report(RUNS,PROJECT,"TX","engineering-sweep",0,f"The Texas throughput sweep selected {choice} Mac workers. [Memory and throughput receipts](national-protocol/mac-sweep/)")
        while True:
            # Operators can point both front ends at the same mounted coordination directory.
            config=HERE/"pilot-locations.json"
            loc=json.loads(config.read_text()) if config.exists() else {}
            inputs=Path(loc.get("data",DATA));runs=Path(loc.get("runs",RUNS));queue=Path(loc.get("queue",QUEUE))
            subprocess.run([sys.executable,"-B",str(HERE/"pilot_queue.py"),str(inputs),str(runs),
                            str(queue),str(PROJECT),str(choice),"mac"],check=True)
            time.sleep(300)


if __name__=="__main__":main()
