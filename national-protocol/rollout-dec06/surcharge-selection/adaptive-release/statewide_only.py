"""Separate a documented statewide-only candidate count from county comparisons."""
import numpy as np
import pandas as pd
from vote_reconciliation import reconcile


def calibrate(blocks, counties, statewide, categories, policy, fields):
    if categories.index.has_duplicates or set(categories.index)!=set(fields):
        raise ValueError("Statewide-only return requires one row per candidate")
    raw=blocks.copy()
    weights={}
    local_targets={}
    for field in fields:
        amount=categories.at[field,"certified"]
        if not isinstance(amount,(int,np.integer)) or not 0<=amount<=statewide[field]:
            raise ValueError("Invalid statewide-only certified count")
        if categories.at[field,"in_block_source"] not in ("included","excluded"):
            raise ValueError("Unknown coverage of statewide-only ballots")
        local_targets[field]=statewide[field]-int(amount)
        votes=pd.to_numeric(blocks[field],errors="raise")
        total=votes.sum()
        if amount and total<=0:raise ValueError("Statewide ballots lack candidate support")
        weights[field]=votes/total if total else votes*0
        # Same statewide support for the separate accounting category in every state.
        if categories.at[field,"in_block_source"]=="included":
            raw[field]=votes-amount*weights[field]
    local,report=reconcile(raw,counties,local_targets,policy,fields)
    result=local.copy()
    report["statewide_only"]={}
    for field in fields:
        amount=int(categories.at[field,"certified"])
        added=weights[field].fillna(0)*amount
        result[field]=local[field]+added
        if abs(added.sum()-amount)>policy["absolute_votes"] or abs(result[field].sum()-statewide[field])>policy["absolute_votes"]:
            report["flags"].append(f"{field}: combined statewide control differs")
        report["statewide_only"][field]=dict(certified=amount,in_block_source=categories.at[field,"in_block_source"],
                                          basis="raw statewide candidate block vote share")
    return result,report
