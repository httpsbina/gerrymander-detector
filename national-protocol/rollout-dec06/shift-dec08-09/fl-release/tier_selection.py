"""Evaluate completed measurements separately for the two geographic tiers."""
def decide(rows, protocol):
    states=protocol['selection_states']
    weights=protocol['county_tree_weights']
    required=protocol['chains']*(protocol['selection_steps']-protocol['burn_in'])
    cutoff=required*protocol['minimum_tier_fraction']
    samples={}
    for row in rows:
        key=row['state'],row['weight']
        if key in samples or key[0] not in states or key[1] not in weights:
            raise ValueError('Unexpected or repeated selection cell')
        if row['retained']!=required or len(set(row['chains']))!=protocol['chains']:
            raise ValueError('Incomplete selection evidence')
        if any(not 0<=row[t]<=required for t in ('compactness','counties')):
            raise ValueError('Invalid tier hits')
        samples[key]=row
    if set(samples)!={(state,float(w)) for w,group in protocol['completed_selection_states'].items() for state in group}:
        raise ValueError('Missing or unexpected complete trial')
    infeasible={}
    eligible=set(weights)
    for state in states:
        measured=[w for w in weights if (state,w) in samples]
        for tier in ('compactness','counties'):
            passing={w for w in measured if samples[state,w][tier]>=cutoff}
            if passing:
                eligible &= passing
            else:
                best=max(measured,key=lambda w:samples[state,w][tier])
                infeasible[f'{state}/{tier}']=dict(weight=best,hits=samples[state,best][tier],retained=required)
    return dict(weight=min(eligible,default=None),infeasible=infeasible)
