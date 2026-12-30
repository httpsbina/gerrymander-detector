"""Print gated Slurm commands for the next wave. This program never submits jobs."""
import argparse
import os
from pathlib import Path
import shlex
import sys
from gate_checks import inspect
from campaign import history, identity, read
from protocol import HERE,P,Inputs,decide,schedule


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path);parser.add_argument("output",type=Path)
    parser.add_argument("--max-districts",type=int,default=2)
    args=parser.parse_args()
    print("set -euo pipefail")
    print("export PROTOCOL_DIR="+shlex.quote(str(HERE)))
    print("export SCIENCE_PYTHON="+shlex.quote(sys.executable))
    script=shlex.quote(str(HERE/"array.sh"))
    for cfg in sorted((HERE/"states").glob("*.json"),key=lambda p:(read(p)["district_count"],p.stem)):
        c=read(cfg)
        if c["district_count"]>args.max_districts: continue
        try:
            checks=inspect(c,args.data/cfg.stem)
            failures={k:v for k,v in checks.items() if v["status"]!="pass"}
            if failures:raise ValueError(failures)
            data=Inputs(c,args.data/cfg.stem)
            identity(cfg,data)
        except (KeyError,ValueError,FileNotFoundError) as e:
            print(f"{cfg.stem}: gate closed ({e})",file=sys.stderr)
            continue
        for tier in P["tiers"]:
            h=history(args.output/P["version"]/cfg.stem/tier)
            if h and decide(h)[0] in ("frozen","stalled","did not converge"):continue
            end=schedule()[len(h)]
            argv=shlex.join([cfg.stem,tier,str(args.data.resolve()),str(args.output.resolve()),"--end",str(end)])
            print(f'job=$(sbatch --parsable --array=0-{P["chains"]-1} {script} worker {argv})')
            print(f'sbatch --dependency="afterok:${{job%%;*}}" {script} audit {argv}')


if __name__=="__main__":main()
