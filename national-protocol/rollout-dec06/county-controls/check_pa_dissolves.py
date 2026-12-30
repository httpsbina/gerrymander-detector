"""Cross-check the delivered shapes against independently dissolved projected blocks."""
from enacted_repair import *
src=HERE/'followup-bundles/PA'
dst=HERE/'block-repair-bundles'/digest(src/'controls.json')/'PA'
audit=json.loads((dst/'enacted-repair.json').read_text())
frame=projected(gp.read_file(dst/'units.gpkg').set_index('unit_id'))
blocks=gp.read_file(audit['census_source']['file'],where="COUNTYFP20 = '091'",columns=['GEOID20','COUNTYFP20']).set_index('GEOID20').to_crs(frame.crs)
result={}
for row in audit['attempts']:
    uid=row['unit'];a=frame.at[uid,'geometry'];b=shapely.union_all(blocks.loc[row['blocks']].geometry)
    result[uid]=dict(equal_topology=bool(a.equals(b)),area_difference_m2=a.area-b.area,perimeter_difference_m=a.length-b.length,symmetric_difference_m2=a.symmetric_difference(b).area)
print('Maximum absolute perimeter difference (m):',max(abs(r['perimeter_difference_m']) for r in result.values()))
(HERE/'PA-projected-block-crosscheck.json').write_text(json.dumps(result,indent=2)+'\n')
