"""Run the Pennsylvania two-cohort pilot through its first 5,000-state audit boundary."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import pickle
import subprocess
import sys
from tempfile import TemporaryDirectory

import pandas as pd
from preflight import HERE, sha

RUNNER=HERE/"pa_runner.py"
DATA=HERE/"run-inputs/precincts.gpkg"
ENV={**os.environ,"PYTHONHASHSEED":"0","PYTHONDONTWRITEBYTECODE":"1","OPENBLAS_NUM_THREADS":"1",
     "VECLIB_MAXIMUM_THREADS":"1","MPLCONFIGDIR":str(HERE/"mpl")}
JOBS=[(cohort,424300+i if cohort=="enacted" else 424400+i,
       "CONG_DIST" if cohort=="enacted" else f"START_{424200+i}")
      for i in range(1,5) for cohort in ("enacted","dispersed")]


def segment(root, job, start, length, previous=None):
    cohort,seed,col=job
    folder=root/cohort/str(seed);folder.mkdir(parents=True,exist_ok=True)
    dest=folder/f"segment-{start:08d}-{start+length:08d}"
    if dest.exists():
        receipt=json.loads((dest/"receipt.json").read_text())
        for name,digest in receipt["files"].items():
            assert sha(dest/name)==digest
        assert receipt["parent"]==(sha(previous) if previous else None)
        return dest/receipt["terminal"]
    import tempfile
    stage=Path(tempfile.mkdtemp(dir=folder,prefix="staging-"))
    args=[sys.executable,"-Bu",str(RUNNER),"--state","pa","--dataset",str(DATA),"--layer","precincts",
          "--assignment-col",col,"--population-col","TOTPOP","--dem-col","G24PREDHAR","--rep-col","G24PRERTRU",
          "--epsilon","0.001","--node-repeats","2","--seed",str(seed),"--steps",str(length),"--sample-every","1",
          "--output-dir",str(stage/"traces"),"--checkpoint-dir",str(stage/"checkpoints")]
    if previous: args+=["--resume-from",str(previous)]
    with (stage/"worker.log").open("xb") as log:
        worker=subprocess.Popen(args,cwd=HERE,env=ENV,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
        (stage/"launch.json").write_text(json.dumps(dict(pid=worker.pid,parent=os.getpid(),argv=args,cwd=str(HERE)),indent=2))
        if worker.wait(): raise RuntimeError(str(stage/"worker.log"))
    trace,=(stage/"traces").glob("*.csv")
    frame=pd.read_csv(trace)
    assert frame.step.tolist()==list(range(start,start+length)) and frame.seed.eq(seed).all()
    assert frame.max_abs_pop_dev.max() <= .001+1e-12
    cp=next((stage/"checkpoints").glob(f"*_next{start+length}.pkl"))
    for file in (stage/"checkpoints").glob("*.pkl"):
        with file.open("rb") as f: saved=pickle.load(f)
        assert saved["seed"]==seed and saved["provenance"]["dataset_sha256"]==sha(DATA)
        assert saved["plan_hash"]==frame.set_index("step").at[saved["next_step"]-1,"plan_hash"]
    files={str(f.relative_to(stage)):sha(f) for f in [trace,*(stage/"checkpoints").glob("*.pkl")]}
    (stage/"receipt.json").write_text(json.dumps(dict(parent=sha(previous) if previous else None,
            terminal=str(cp.relative_to(stage)),files=files),indent=2))
    stage.rename(dest)
    return dest/cp.relative_to(stage)


def smoke(root,job):
    a=segment(root/"whole",job,0,12)
    b=segment(root/"split",job,0,6); b=segment(root/"split",job,6,6,b)
    with a.open("rb") as f,b.open("rb") as g: assert pickle.load(f)==pickle.load(g)
    traces=[]
    for arm in ("whole","split"):
        traces.append(pd.concat([pd.read_csv(f) for f in sorted((root/arm/job[0]/str(job[1])).glob("segment-*/traces/*.csv"))],ignore_index=True))
    pd.testing.assert_frame_equal(*traces,check_exact=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, default=5000)
    target = parser.parse_args().through
    if target < 5000 or target % 5000:
        parser.error("--through must be a positive multiple of 5000")
    assert sha(DATA)==json.loads((HERE/"run-inputs/starts.json").read_text())["sha256"]
    root=HERE/"campaign";root.mkdir(exist_ok=True)
    import fcntl
    with (root/"controller.lock").open("a") as lock,ThreadPoolExecutor(max_workers=2) as pool:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with TemporaryDirectory(dir=HERE) as tmp:
            list(pool.map(lambda job:smoke(Path(tmp),job),JOBS[:2]))
        print("Both cohort resume replays passed",flush=True)
        previous={j:None for j in JOBS}
        for start in range(0,target,1000):
            results=pool.map(lambda j:segment(root,j,start,1000,previous[j]),JOBS)
            previous=dict(zip(JOBS,results))
            print("All eight committed",start+1000,flush=True)


if __name__=="__main__":
    main()
