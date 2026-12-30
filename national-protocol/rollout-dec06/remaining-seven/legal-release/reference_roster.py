"""Validate a complete scoring assignment while retaining the enacted legal footprint."""
import pandas as pd

def reference_rosters(units, plan, control, root, districts):
    legal = units[plan]
    if legal.isna().any():
        raise ValueError("Missing legal reference label")
    assigned = legal.ne("ZZ")
    defined = units.loc[assigned]
    if defined[plan].nunique() != districts:
        raise ValueError("Incomplete legal reference")
    if assigned.all():
        return defined, legal
    path = control["scoring_rosters"][plan]
    if path not in control["files"]:
        raise ValueError("Unpinned compactness roster")
    roster = pd.read_csv(root/path, dtype=str).set_index("unit_id", verify_integrity=True)
    if set(roster.index) != set(units.index):
        raise ValueError("Compactness roster coverage differs")
    roster = roster.loc[units.index]
    scores = roster.compactness_district
    if (not roster.as_drawn.replace("UNASSIGNED","ZZ").eq(legal).all()
            or not scores[assigned].eq(legal[assigned]).all()
            or not scores.isin(defined[plan]).all()
            or units.loc[~assigned,"population"].ne(0).any()):
        raise ValueError("Invalid scoring-only reference assignment")
    return defined, scores
