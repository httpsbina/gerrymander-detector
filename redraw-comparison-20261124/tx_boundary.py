"""Recover the archived Texas maximum-gain windows and margins to the next seat."""
from pathlib import Path
import pandas as pd

base = Path(__file__).resolve().parent/'historical'
tips = pd.read_csv(base/'district_tipping_shares.csv').query("state=='tx'")
summary = pd.read_csv(base/'map_summary.csv').query("state=='tx'")
rows = []
for (contest,swing,plan), group in tips.groupby(['contest','swing','map']):
    scores = summary.loc[(summary.contest==contest)&(summary.swing==swing)&(summary['map']==plan)].set_index('width_pp')
    group = group.sort_values('tipping_share_pct')
    row = dict(contest=contest,swing=swing,plan=plan)
    for width in (1.,1.5,2.):
        start = scores.at[width,'continuous_witness_start_pct']
        upper = start + width
        inside = group[group.tipping_share_pct.between(start,upper,inclusive='left')]
        ids = '|'.join(map(str,inside.district))
        assert ids == scores.at[width,'continuous_witness_districts']
        row[f'gain_{width}'] = len(inside)
        if width==1.5:
            last = inside.iloc[-1]
            following = group[group.tipping_share_pct>=upper].iloc[0]
            row.update(start_pct=start, upper_pct=upper, deciding=int(last.district),
                       inside_pp=upper-last.tipping_share_pct, next_district=int(following.district),
                       outside_pp=following.tipping_share_pct-upper)
    rows.append(row)
pd.DataFrame(rows).to_csv(base/'texas-window-margins.csv',index=False)
