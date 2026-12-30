"""Complete four-state tests in ascending order after two disqualified weights."""
import json
from surcharge_selection import ROOT,PREVIOUS,collect
from protocol import digest
from pilot_queue import atomic_text

STATES=('NC','AL','TX','PA')
WEIGHTS=(0.25,0.5,0.75,1.0,1.5)
RELEASE=ROOT/'adaptive-release'

def cells(weight):
    if weight==0.25:return STATES[:2]
    if weight==0.5:return STATES[:3]
    return STATES

def cell(state,weight):
    if weight!=0.25:return collect(state,weight)
    files=[PREVIOUS/state/str(weight)/f'chain-{i}/shares.json' for i in range(8)]
    hits=0
    for i,p in enumerate(files):
        rec=json.loads(p.read_text())
        assert (rec['state'],rec['weight'],rec['chain'],rec['retained'])==(state,weight,i,2500)
        hits+=rec['both']
    return dict(state=state,weight=weight,both=hits,retained=20000,chains=[digest(p) for p in files])

def verify_lock(lock):
    rows=[cell(r['state'],r['weight']) for r in lock['rows']]
    if rows!=lock['rows']:raise ValueError('Changed trial receipts')
    # The production validator independently checks the adaptive stopping sequence.
    return rows
