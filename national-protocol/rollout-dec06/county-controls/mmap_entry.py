"""Bridge existing baseline supervisors to verified disk-backed worker inputs."""
import runpy,sys,time
from pathlib import Path
def dispatch(args):
    _,state,tier,_,_,*options=args
    folder=Path(__file__).resolve().parent
    while not (folder/'mmap-bundles'/state/(tier+'-verified.json')).exists():time.sleep(3)
    chain=options[options.index('--chain')+1] if '--chain' in options else 'None'
    end=options[options.index('--end')+1]
    script=folder/'mmap_stage.py'
    sys.argv=[str(script),'stage',state,tier,chain,end]
    runpy.run_path(str(script),run_name='__main__')
