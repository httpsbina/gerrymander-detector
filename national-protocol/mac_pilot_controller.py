"""Run state-specific compact-bundle calibration under the local pressure guard."""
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
    from baseline_service import main as run_baselines
    run_baselines()


if __name__=="__main__":main()
