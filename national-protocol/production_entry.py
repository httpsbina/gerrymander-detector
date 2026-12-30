"""Operational production entry. Keep the sealed engine available for replay."""
from pathlib import Path
import runpy
import sys
import campaign
from protocol import P
from start_policy import installed

def main():
    if sys.argv[1]=='compact-stage':
        script=Path(sys.argv[2])
        sys.argv=[str(script),*sys.argv[3:]]
        state=sys.argv[2];tier=sys.argv[sys.argv.index('--tier')+1]
        if tier!='baseline':raise SystemExit('Administrative hold pending threshold definition')
        from compact_dispatch import RUNS
        with installed(RUNS/P['version']/state/tier):
            runpy.run_path(str(script),run_name='__main__')
    else:
        action,state,tier,_,output=sys.argv[1:6]
        if action!='gate' and tier!='baseline':raise SystemExit('Administrative hold pending threshold definition')
        with installed(Path(output)/P['version']/state/tier):campaign.main()

if __name__=='__main__':main()
