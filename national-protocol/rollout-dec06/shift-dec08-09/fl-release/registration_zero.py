"""Apply a source-specific structural zero to modeled candidate votes."""
import pandas as pd


def apply(blocks, registration, voters, converted, fields):
    """Return a modeled copy and a ledger for populated blocks outside the conversion."""
    for counts in (registration, voters):
        if not counts.index.is_unique or not counts.index.isin(blocks.index).all():
            raise ValueError("Unexpected block identifiers in registration or voter file")
        if counts.isna().any() or (counts < 0).any() or (counts % 1 != 0).any():
            raise ValueError("Invalid registration or voter count")
    if registration.empty or voters.empty or registration.eq(0).any():
        raise ValueError("Expected the approved positive-only registration product")
    if not blocks.index.is_unique or not converted.isin(blocks.index).all():
        raise ValueError("Unexpected Census block inventory")
    missing = blocks.population.gt(0) & ~blocks.index.isin(converted)
    eligible = missing & ~blocks.index.isin(registration.index) & voters.reindex(blocks.index,fill_value=0).eq(0)
    zero = eligible & blocks[fields].isna().all(axis=1)
    result = blocks.copy()
    result.loc[zero, fields] = 0.
    return result, result.index[zero].tolist()
