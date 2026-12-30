"""County calibration of allocated candidate votes, with pre-adjustment review limits."""
import gzip
import io
import os
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd


def reconcile(blocks, returns, statewide, policy, fields):
    """Rows are indexed by block. Return adjusted votes, county factors, and all issues.

    A county factor and the immutable input exactly specify each block adjustment.
    The zero-fill ledger identifies every missing entry that was treated as zero.
    """
    flags, factors, fills = [], [], {}
    adjusted = pd.DataFrame(index=blocks.index)
    county = blocks["county"]
    if not blocks.index.is_unique or blocks.index.hasnans or county.isna().any():
        flags.append("Missing or duplicate block identity or missing county")
    if not returns.index.is_unique:
        flags.append("Duplicate county controls")
        returns=returns.loc[~returns.index.duplicated(keep=False)]
    population = pd.to_numeric(blocks["population"], errors="coerce")
    codes = set(county.dropna()) | set(returns.index)
    for field in fields:
        if field not in blocks:
            flags.append(f"{field}: missing block field")
            continue
        values = pd.to_numeric(blocks[field], errors="coerce").astype(float)
        empty = blocks[field].isna() & population.eq(0)
        fills[field] = blocks.index[empty].tolist()
        values = values.mask(empty, 0)
        invalid = ~np.isfinite(values) | values.lt(0)
        if invalid.any():
            flags.append(f"{field}: {invalid.sum()} invalid or unresolved block values")
        raw = values.groupby(county).sum()
        target = statewide.get(field)
        valid_target=isinstance(target,(int,np.integer)) and target>=0
        if not valid_target:
            flags.append(f"{field}: missing or invalid statewide control")
        elif not invalid.any() and abs(values.sum()-target) > target*policy["state_fraction"]:
            flags.append(f"{field}: statewide change exceeds materiality")
        if field not in returns:
            flags.append(f"{field}: county controls missing")
            continue
        official = pd.to_numeric(returns[field],errors="coerce")
        bad = ~np.isfinite(official) | official.lt(0) | official.mod(1).ne(0)
        if not bad.any() and official.sum()!=target:
            flags.append(f"{field}: county controls disagree with statewide control")
        scales = {}
        invalid_counties = set(county[invalid])
        for code in sorted(codes):
            if code not in raw or code not in official or bad.get(code,True):
                flags.append(f"{field}/{code}: coverage or certified count invalid")
                continue
            if code in invalid_counties:
                continue
            total, certified = float(raw[code]), int(official[code])
            gap = certified-total
            if abs(gap)>policy["county_votes"] and abs(gap)>policy["county_fraction"]*certified:
                flags.append(f"{field}/{code}: county change {gap:+.8g} exceeds materiality")
            if total==0 and certified>0:
                flags.append(f"{field}/{code}: no existing candidate votes to distribute shortfall")
                continue
            scale = certified/total if total else 1.
            scales[code] = scale
            factors.append(dict(field=field,county=code,raw=total,certified=certified,
                                adjustment=gap,factor=scale))
        adjusted[field] = values * county.map(scales)
        post = adjusted[field].groupby(county).sum()
        for code in scales:
            if abs(post[code]-official[code])>policy["absolute_votes"]:
                flags.append(f"{field}/{code}: post-adjustment residual exceeds tolerance")
        if adjusted[field].notna().all() and valid_target and abs(adjusted[field].sum()-target)>policy["absolute_votes"]:
            flags.append(f"{field}: statewide post-adjustment residual exceeds tolerance")
    return adjusted, dict(flags=flags,factors=factors,zero_fills=fills)


def write_adjustments(path, blocks, adjusted):
    """Publish one compressed row per changed block and candidate, including zero fills."""
    with NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        temp=stream.name
    try:
        with open(temp,"wb") as dest, gzip.GzipFile(filename="",fileobj=dest,mode="wb",mtime=0) as zipped, io.TextIOWrapper(zipped) as out:
            out.write("block,county,field,raw,adjusted,delta,reason\n")
            for field in adjusted:
                raw=blocks[field]
                after=adjusted[field]
                used=after.notna() & (raw.isna() | raw.ne(after))
                rows=pd.DataFrame({"block":blocks.index[used],"county":blocks.loc[used,"county"],
                    "field":field,"raw":raw[used],"adjusted":after[used],"delta":after[used]-raw[used].fillna(0),
                    "reason":np.where(raw[used].isna(),"unpopulated missing block","county proportional adjustment")})
                rows.to_csv(out,index=False,header=False)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
