"""Place evidence-backed electoral corrections before ordinary county reconciliation."""
import numpy as np
import pandas as pd

def county_only(capacity, existing, remainder):
    """Simultaneous candidate-specific rule 2 proposals, capped by shared room."""
    allocations = np.zeros(existing.shape)
    room = capacity.copy()
    left = remainder.copy()
    for _ in range(len(room)+1):
        if left.max() < 1e-10:
            return allocations
        weights = np.where(room[:,None]>1e-12, existing, 0.)
        totals = weights.sum(axis=0)
        if ((left>1e-10) & (totals==0)).any():
            raise ValueError('Insufficient recorded headroom with existing candidate votes')
        proposed = weights * np.divide(left,totals,out=np.zeros_like(left),where=totals>0)
        amounts = proposed.sum(axis=1)
        scale = np.minimum(1.,np.divide(room,amounts,out=np.ones_like(room),where=amounts>0))
        placed = proposed*scale[:,None]
        allocations += placed
        room = np.maximum(0.,room-placed.sum(axis=1))
        left = np.maximum(0.,left-placed.sum(axis=0))
    raise ValueError('County placement did not finish')


def place(existing, turnout, all_known, eligible, correction):
    """Return the identified-block and rule 2 fallback increments for one county and contest."""
    if (existing.ndim!=2 or existing.shape[1]!=len(correction) or
            any(len(x)!=len(existing) for x in (turnout,all_known,eligible)) or eligible.dtype!=bool):
        raise ValueError('Inconsistent placement roster')
    if (not np.isfinite(existing).all() or not np.isfinite(all_known).all() or
            not np.isfinite(correction).all() or np.any(existing<0) or np.any(correction<0) or
            np.any(all_known+1e-6<existing.sum(axis=1)) or np.any(turnout<0) or
            np.isinf(turnout).any() or not np.isfinite(turnout[eligible]).all()):
        raise ValueError('Invalid documented placement inputs')
    room=np.where(np.isfinite(turnout),np.maximum(0.,turnout-all_known),0.)
    total=room[eligible].sum()
    demand=correction.sum()
    primary=np.zeros_like(existing,dtype=float)
    if total and demand:
        primary[eligible]=np.outer(room[eligible]/total,correction*min(1.,total/demand))
    remainder=np.maximum(0.,correction-primary.sum(axis=0))
    fallback=county_only(np.where(eligible,0.,room),existing,remainder)
    if np.any((primary+fallback).sum(axis=1)>room+1e-6):
        raise ValueError('Placement exceeded recorded turnout')
    return primary,fallback


def apply_records(blocks, records, support, fields):
    """Records hold signed county-only amounts or positive documented precinct amounts.

    Each precinct group has a distinct set of supported block IDs and a full county
    roster with turnout and known all-candidate presidential votes. One identified
    group per county/contest keeps shared turnout from being counted twice.
    """
    result=blocks.copy()
    log=[]
    if records.duplicated(['county','contest','kind']).any():
        raise ValueError('Duplicate placement group')
    for (county,contest),group in records.groupby(['county','contest'],sort=True):
        cols=[contest+'_D',contest+'_R']
        if not set(cols)<=set(fields):
            raise ValueError('Unknown placement contest')
        idx=result.index[result.county==county]
        if not len(idx):
            raise ValueError('Unknown placement county')
        known=result.loc[idx,cols].to_numpy(dtype=float,copy=True)
        for row in group.sort_values('kind').itertuples():
            delta=np.array([row.D,row.R],dtype=float)
            if not np.isfinite(delta).all() or not isinstance(row.evidence,str) or not row.evidence.strip():
                raise ValueError('Missing documented amounts or evidence')
            if not np.isfinite(known).all() or (known<0).any():
                raise ValueError('Supply verified known contributions for the full county')
            if row.kind=='county_only':
                totals=known.sum(axis=0)
                if ((delta!=0)&(totals==0)).any() or (totals+delta<0).any():
                    raise ValueError('County correction has insufficient existing support')
                addition=known*np.divide(delta,totals,out=np.zeros_like(delta),where=totals>0)
                primary=np.zeros_like(addition)
                fallback=addition
            elif row.kind=='precinct':
                s=support[(support.county==county)&(support.contest==contest)].set_index('block',verify_integrity=True)
                if set(s.index)!=set(idx) or not s.eligible.isin([0,1]).all() or not s.eligible.any():
                    raise ValueError('Identified precinct placement requires a complete county roster and recipients')
                s=s.loc[idx]
                already=s.all_known.to_numpy()+ (known-blocks.loc[idx,cols].to_numpy()).sum(axis=1)
                primary,fallback=place(known,s.turnout.to_numpy(float),already,s.eligible.to_numpy(bool),delta)
            else:
                raise ValueError('Unknown correction kind')
            known+=primary+fallback
            log.append(dict(county=county,contest=contest,kind=row.kind,evidence=row.evidence,
                            primary=primary.sum(axis=0).tolist(),rule2=fallback.sum(axis=0).tolist()))
        result.loc[idx,cols]=known
    return result,log
