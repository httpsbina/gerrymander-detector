"""Temporary NCRC scheduling policy. No changes to the statistical protocol."""
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import Counter

ET = ZoneInfo('America/New_York')
START = datetime(2026,12,20,23,13,tzinfo=ET)
CUTOFF = datetime(2027,1,3,9,tzinfo=ET)
GROUPS = (('CA',), ('UT','TN'), ('OH',), ('NC',), ('TX',), ('AL',), ('FL',))
CAPS = (8, 4, 4, 4, 3, 3, 8)
RANK = {st:i for i,group in enumerate(GROUPS) for st in group}
FOLLOWUPS = ('PA','WI','GA','NY','AZ')

def successors(terminal):
    """Two independent groups of eight, advancing on committed decisions only."""
    ready=[]
    if terminal('FL','baseline'):
        ready.append('PA')
    if terminal('TX','counties'):
        ready.append('WI')
    waiting=iter(FOLLOWUPS[2:])
    active=[]
    for st in ready:
        if not terminal(st,'baseline'):
            active.append(st)
        else:
            nxt=next(waiting,None)
            if nxt:ready.append(nxt)
    return tuple(active)

def active(instant=None):
    return START <= (instant or datetime.now(ET)) < CUTOFF

def allowed(key):
    st,t,_,_=key
    if st in ('CA','FL','OH'):
        return t=='baseline'
    if st in ('NC','TX','AL'):
        return t in ('compactness','counties')
    return st in ('UT','TN','MI') and t in ('baseline','feasibility','compactness','counties')

def select(occupied, candidate, ohio_frozen=False):
    counts=Counter(k[0] for k in occupied)
    for group,cap in zip(GROUPS,CAPS):
        # After confirmation the first four FL slots inherit Ohio's rank.
        # The remaining Florida chains still backfill behind Alabama.
        if ohio_frozen and group == ('OH',):
            group = ('FL',)
        if sum(counts[s] for s in group)>=cap:
            continue
        for st in sorted(group,key=counts.__getitem__):
            job=candidate(st)
            if job and allowed(job):
                return job

    # Extra capacity after the original poster allocations, NC first.
    if ohio_frozen:
        for st in ('NC','TX'):
            if counts[st]<8:
                job=candidate(st)
                if job and allowed(job):return job

        # Michigan may use only spare slots after every poster assignment.
        if counts['MI'] < 4:
            job=candidate('MI')
            if job and job[0]=='MI' and allowed(job):return job

def donors(busy, limit, next_key, ohio_frozen=False, successors=()):
    # Keep highest priority slots, never interrupt an audit. Drain only at commits.
    reserved = set([k for k in busy if k[0]=='FL'][:4]) if ohio_frozen else set()
    overflow=set()
    if ohio_frozen:
        for st in ('NC','TX'):
            overflow.update([k for k in busy if k[0]==st][CAPS[RANK[st]]:])
    def priority(key):
        if key[0] in successors and key[1]=='baseline':
            return len(GROUPS)+3+successors.index(key[0])
        if key[0]=='MI':return len(GROUPS)+2
        if key in overflow:return len(GROUPS)+(key[0]=='TX')
        return RANK['OH'] if key in reserved else RANK.get(key[0],99)
    kept=Counter()
    extra=[]
    used=sum(k[2] is None for k in busy)
    for key in sorted(busy,key=priority):
        if key[2] is None:
            continue
        rank=priority(key)
        successor=key[0] in successors and key[1]=='baseline'
        if not (allowed(key) or successor) or kept[rank]>=(CAPS+(4,5,4,8,8))[rank] or used>=limit:
            extra.append(key)
        else:
            kept[rank]+=1
            used+=1
    if not extra and next_key and used>=limit:
        rank=RANK['OH'] if next_key[0]=='FL' and ohio_frozen and len(reserved)<4 else priority(next_key)
        if ohio_frozen and next_key[0] in ('NC','TX') and sum(k[0]==next_key[0] for k in busy)>=CAPS[rank]:
            rank=len(GROUPS)+(next_key[0]=='TX')
        low=[k for k in busy if k[2] is not None and priority(k)>rank]
        if low:
            extra=[max(low,key=priority)]
    return extra
