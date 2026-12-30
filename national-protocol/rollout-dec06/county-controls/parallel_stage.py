"""Run a baseline or constrained stage with its pinned release and start policy."""
from pathlib import Path
import sys
release=Path(sys.argv[1]).resolve()
national=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(release),str(national)]
import campaign
from start_policy import installed
args=sys.argv[2:]
state,tier=args[1:3]
root=Path(args[4])/'1.0.4'/state/tier
root.mkdir(exist_ok=True,parents=True)
with installed(root):
    sys.argv=[str(release/'campaign.py'),*args]
    campaign.main()
