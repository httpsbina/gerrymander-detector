"""Resume the legacy eight-chain transfer pilot with a bounded compute decision."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import fcntl
import json
from pathlib import Path
import pickle
from zoneinfo import ZoneInfo

from audit_wave import audit, save_new
from review_pilot import publish
from run_pilot import DATA, HERE, JOBS, RUNNER, segment, sha

CUTOFF = datetime(2026,12,14,17,tzinfo=ZoneInfo("America/New_York"))
ROOT = HERE/"campaign"
DIAG = ROOT/"diagnostics"
START = 26000


def slow_criteria(report):
    end = report["states_per_chain"]
    if end < 50000: return set()
    return {(r["cohort"],r["metric"],key) for r in report["rows"] for key in ("bulk_ess","tail_ess")
            if r[key] is not None and r[key] < r["ess_screening_minimum"] and r[key]*1000000/end < 800}


def main():
    now = lambda: datetime.now(CUTOFF.tzinfo)
    with (ROOT/"review.lock").open("a") as review, (ROOT/"controller.lock").open("a") as controller:
        for lock in (review,controller): fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        data_pin = json.loads((HERE/"run-inputs/starts.json").read_text())["sha256"]
        if sha(DATA) != data_pin: raise ValueError("Changed pilot input")
        positions, heads = {}, {}
        for job in JOBS:
            cohort,seed,_ = job
            folder = ROOT/cohort/str(seed)
            parent = None
            end = 0
            for part in sorted(folder.glob("segment-*")):
                if part.name != f"segment-{end:08d}-{end+1000:08d}": raise ValueError("Gap in PA chain")
                parent = segment(ROOT,job,end,1000,parent)
                end += 1000
            if end < START: raise ValueError("Missing 26,000-state continuation")
            with parent.open("rb") as stream: cp=pickle.load(stream)
            if (cp["next_step"],cp["seed"],cp["provenance"]["dataset_sha256"],cp["provenance"]["runner_sha256"])!=(end,seed,data_pin,sha(RUNNER)):
                raise ValueError("Invalid terminal provenance")
            positions[job],heads[job]=end,parent
        print("Verified resume heads",[(j[1],v,sha(heads[j])) for j,v in positions.items()],flush=True)
        reason="December 14 cutoff"
        with ThreadPoolExecutor(max_workers=2) as pool:
            while now()<CUTOFF:
                low=min(positions.values())
                end=low//5000*5000
                path=DIAG/f"{end:08d}.json"
                if not path.exists(): save_new(path,json.dumps(audit(end),indent=2,allow_nan=False)+"\n")
                latest=json.loads(path.read_text())
                prior=json.loads((DIAG/f"{end-5000:08d}.json").read_text())
                passed=publish(latest,prior,DIAG)
                if passed and all(r["passed"] for r in prior["rows"]):
                    reason="Two consecutive legacy pilot passes";break
                if slow_criteria(latest) & slow_criteria(prior):
                    reason="Repeated sub-floor projected ESS";break
                if low>=1000000:
                    reason="Step cap";break
                if now()>=CUTOFF: break
                batch=[j for j in JOBS if positions[j]==low][:2]
                futures=[pool.submit(segment,ROOT,j,low,1000,heads[j]) for j in batch]
                for j,future in zip(batch,futures):
                    heads[j]=future.result();positions[j]+=1000
        # An in-flight 1,000-state pair may drain after cutoff. Use timestamps for the as-of report.
        record_time=min(now(),CUTOFF)
        counts={str(j[1]):max(int(p.name.rsplit("-",1)[1]) for p in (ROOT/j[0]/str(j[1])).glob("segment-*")
                       if (p/"receipt.json").stat().st_mtime<=record_time.timestamp()) for j in JOBS}
        end=min(counts.values())//5000*5000
        path=DIAG/f"{end:08d}.json"
        if not path.exists():save_new(path,json.dumps(audit(end),indent=2,allow_nan=False)+"\n")
        latest=json.loads(path.read_text())
        publish(latest,json.loads((DIAG/f"{end-5000:08d}.json").read_text()),DIAG)
        report={"reason":reason,"as_of":record_time.isoformat(),"cutoff":CUTOFF.isoformat(),"committed_as_of":counts,
                "final_heads":{str(j[1]):sha(heads[j]) for j in JOBS},"audited_steps":end,
                "passed":sum(r["passed"] for r in latest["rows"]),"criteria":len(latest["rows"]),"audit_sha256":sha(path)}
        save_new(ROOT/"december-cutoff-report.json",json.dumps(report,indent=2)+"\n")
        with (HERE.parent/"HANDOFF.md").open("a") as f:
            f.write(f"\n## Pennsylvania transfer pilot cutoff report\n\n{reason}. At {record_time.isoformat()}, "
                    f"the matched {end:,}-state audit passed {report['passed']}/{report['criteria']}. "
                    "[As-of chain counts and terminal hashes](pennsylvania-pilot-20261201/campaign/december-cutoff-report.json)\n")


if __name__=="__main__":main()
