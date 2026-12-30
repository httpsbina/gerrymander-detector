"""Time a cold interpreter resuming a copied Texas engineering prefix."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time


def worker(root, goal, spawned):
    worker_cpu = process_time()
    from campaign import run_chain
    from time_texas import inputs

    imported = perf_counter()
    data, _ = inputs()
    loaded = perf_counter()
    first = {}
    def mark(phase, step):
        if phase not in first:
            first[phase] = (step, perf_counter(), process_time())
    # Finish a normal segment to exercise the same writer and RNG restoration.
    run_chain(root, data, {"timing_only":True}, "baseline", 0, goal, mark)
    pos, restored, cpu = first["startup"]
    print(json.dumps({
        "prefix_steps":pos, "next_step":first["logging"][0],
        "spawn_and_import_wall_s":imported-spawned, "input_load_wall_s":loaded-imported,
        "prefix_verification_and_state_restore_wall_s":restored-loaded,
        "ready_for_first_proposal_wall_s":restored-spawned,
        "first_proposal_wall_s":first["proposal_and_feasibility"][1]-restored,
        "first_score_including_cold_caches_wall_s":first["scoring"][1]-first["proposal_and_feasibility"][1],
        "first_log_wall_s":first["logging"][1]-first["scoring"][1],
        "first_logged_draw_since_spawn_wall_s":first["logging"][1]-spawned,
        "worker_cpu_through_first_log_s":first["logging"][2]-worker_cpu,
    }))


if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--worker":
        worker(Path(sys.argv[2]),int(sys.argv[3]),float(sys.argv[4]))
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument("chain_dir",type=Path)
        parser.add_argument("prefix_steps",type=int)
        parser.add_argument("output",type=Path)
        args=parser.parse_args()
        if args.prefix_steps<100 or args.prefix_steps%100:
            raise ValueError("Choose a committed 100-state boundary")
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"chain-0").mkdir()
            for end in range(100,args.prefix_steps+1,100):
                segment=args.chain_dir/f"{end:08d}"
                shutil.copytree(segment, root/"chain-0"/segment.name)
            cmd=[sys.executable,"-B",__file__,"--worker",str(root),str(args.prefix_steps+100)]
            result=subprocess.check_output([*cmd,str(perf_counter())],text=True)
        with args.output.open("x") as f:
            json.dump(json.loads(result),f,indent=2)
