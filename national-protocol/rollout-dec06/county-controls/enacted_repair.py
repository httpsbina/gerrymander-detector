"""Rebuild from verified Census blocks where possible and screen fallback repairs on enacted maps."""
import hashlib,json,os,sys
from pathlib import Path
from tempfile import TemporaryDirectory
import geopandas as gp
import pandas as pd
import numpy as np
import shapely
from scipy.spatial.distance import cdist
from native_boundary import restore_native

HERE=Path(__file__).resolve().parent
TARGET='091:003410:4|0+091:003420:4|0'
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def projected(units):
    w,s,e,n=units.to_crs(4326).total_bounds
    return units.to_crs(f'+proj=laea +lat_0={(s+n)/2} +lon_0={(w+e)/2} +datum=WGS84 +units=m')
def census_unit(points,crs,unit):
    root=HERE.parents[2]/'pennsylvania-pilot-20261201'
    path=root/'inputs/pa-2020-blocks.zip'
    pin=json.loads((root/'preflight.json').read_text())
    assert digest(path) in json.dumps(pin)
    ids=sorted(points.index[points.unit_id==unit].astype(str))
    assert ids and all(len(s)==15 and s.startswith('42091') for s in ids)
    blocks=gp.read_file(path,where="COUNTYFP20 = '091'",columns=['GEOID20','COUNTYFP20']).set_index('GEOID20',verify_integrity=True).loc[ids]
    shape=shapely.union_all(blocks.to_crs(crs).geometry)
    if shape.geom_type not in ('Polygon','MultiPolygon') or not shape.is_valid or shape.is_empty:raise ValueError('Invalid block dissolve')
    return shape,dict(blocks=ids,source=str(path),sha256=digest(path),url=json.loads((root/'sources.json').read_text())['sources'][path.name])
def scores(native,frame,points,refs,protocol):
    from protocol import silhouette
    pts=points.to_crs(frame.crs)
    xy=np.column_stack([pts.geometry.x,pts.geometry.y])
    mass=pts.population.to_numpy();index=native.index.get_indexer(pts.unit_id)
    assert (index>=0).all()
    radius=np.sqrt(np.average(((xy-np.average(xy,axis=0,weights=mass))**2).sum(axis=1),weights=mass))
    draws=np.random.default_rng(protocol['silhouette_seed']).choice(len(pts),protocol['silhouette_size'],p=mass/mass.sum())
    distances=cdist(xy[draws],xy[draws])
    results={};methods={}
    for ref in refs:
        labels=pd.factorize(native[ref],sort=True)[0];pl=labels[index]
        center=np.stack([np.average(xy[pl==j],axis=0,weights=mass[pl==j]) for j in np.unique(labels)])
        radial=np.linalg.norm(xy-center[pl],axis=1);pp=[];fallback=[]
        for j in np.unique(labels):
            try:g=shapely.union_all(frame.geometry[labels==j])
            except shapely.GEOSException:
                # Invalid projected unit inputs can make the pre-repair union undefined.
                # Dissolve original polygons before projection to preserve the enacted boundary.
                g=gp.GeoSeries([shapely.union_all(native.geometry[labels==j])],crs=native.crs).to_crs(frame.crs).iloc[0]
                fallback.append(int(j))
            if g.area<=0 or g.length<=0:raise ValueError('Undefined district compactness')
            pp.append(4*np.pi*g.area/g.length**2)
        results[ref]=dict(mean_distance_km=np.average(radial,weights=mass)/1000,normalized_rms_radius=np.sqrt(np.average(radial**2,weights=mass))/radius,population_silhouette=silhouette(distances,pl[draws]),mean_polsby_popper=np.mean(pp))
        methods[ref]=fallback
    return results,methods
def compare(before,after):
    if not before or set(before)!=set(after) or any(not row or set(row)!=set(after[k]) for k,row in before.items()):
        raise ValueError('Map or statistic inventory differs across sides')
    changes={k:{m:(abs(after[k][m]-value)/abs(value) if value else 0. if after[k][m]==0 else None) for m,value in metrics.items()} for k,metrics in before.items()}
    return changes,all(v is not None and np.isfinite(v) and v<.001 for metrics in changes.values() for v in metrics.values())
def repair(src,dst,report,release=None):
    release=release or HERE.parent/'population-release'
    ctrl=json.loads((src/'controls.json').read_text());pin=digest(src/'units.gpkg')
    assert pin==ctrl['files']['units.gpkg']
    native=gp.read_file(src/'units.gpkg',layer='units').set_index('unit_id',verify_integrity=True).sort_index()
    before=projected(native);after=native.copy()
    bad=before.index[~before.is_valid | (before.area<=0)]
    audit=dict(input_sha256=pin,attempts=[],failed=[],rule='every enacted geography statistic has relative change strictly below 0.001')
    if dst.exists():
        staged=json.loads((dst/'controls.json').read_text())
        assert all(digest(dst/name)==value for name,value in staged['files'].items())
        frozen_report=dst/'enacted-repair.json'
        prior=json.loads(frozen_report.read_text())
        if prior['input_sha256']!=pin:raise ValueError('Staged repair source has changed')
        report.write_bytes(frozen_report.read_bytes())
        return not prior['failed']
    if len(bad):
        try:
            assert digest(src/'points.gpkg')==ctrl['files']['points.gpkg']
            pts=gp.read_file(src/'points.gpkg',layer='points').set_index('point_id',verify_integrity=True).sort_index()
            archive=HERE.parent/src.name
            archives=list(archive.glob('tl_*_tabblock20.zip'))
            is_pa=src.name=='PA'
            mapping_file=src/'block_units.csv.gz'
            authoritative=is_pa or (len(archives)==1 and mapping_file.name in ctrl['files'])
            if authoritative:
                if is_pa:
                    origin=HERE.parents[2]/'pennsylvania-pilot-20261201'
                    archive=origin/'inputs/pa-2020-blocks.zip'
                    expected=json.loads((origin/'preflight.json').read_text())
                    assert digest(archive) in json.dumps(expected)
                    url=json.loads((origin/'sources.json').read_text())['sources'][archive.name]
                    mapping=pd.read_csv(origin/'validated-topology/block_to_unit.csv',dtype=str)
                    assert digest(origin/'validated-topology/block_to_unit.csv')==json.loads((origin/'validated-topology/report.json').read_text())['output_sha256']['block_to_unit.csv']
                else:
                    assert digest(mapping_file)==ctrl['files'][mapping_file.name]
                    mapped=pd.read_csv(mapping_file,dtype=str).set_index('block',verify_integrity=True)
                    roster=src/'resident_blocks.csv.gz'
                    assert digest(roster)==ctrl['files'][roster.name]
                    census_ids=pd.read_csv(roster,dtype={'block':str},usecols=['block']).block
                    assert len(census_ids)==len(mapped) and set(census_ids)==set(mapped.index)
                    archive=archives[0]
                    receipt=json.loads(Path(str(archive)+'.receipt.json').read_text())
                    assert digest(archive)==receipt['sha256']
                    url=receipt['url']
                audit['census_source']=dict(file=str(archive),sha256=digest(archive),url=url)
                audit['rule']='verified Census block dissolves authoritative; report enacted changes'
                all_ids=pts.index[pts.unit_id.isin(bad)].astype(str)
                counties=sorted(set(i[2:5] for i in all_ids))
                features=gp.read_file(archive,columns=['GEOID20','COUNTYFP20'],where="COUNTYFP20 IN ("+",".join("'"+c+"'" for c in counties)+")").set_index('GEOID20',verify_integrity=True)
            block_stage=native.copy()
            fallback_units=[]
            for uid in bad:
                g=before.loc[uid,'geometry']
                ids=sorted(pts.index[pts.unit_id==uid].astype(str))
                use_blocks=(authoritative and bool(ids) and all(len(v)==15 and v.isdigit() for v in ids)
                            and set(ids).issubset(features.index))
                if use_blocks and not is_pa:
                    documented=sorted(mapped.index[mapped.unit_id==uid])
                    use_blocks=ids==documented
                if is_pa and not use_blocks:raise ValueError(f'Missing required Census blocks in {uid}')
                if use_blocks:
                    if is_pa:assert set(ids)==set(mapping.loc[mapping.UNIQUE_ID.isin(uid.split('+')),'GEOID20'].str[:15])
                    candidate=shapely.union_all(features.loc[ids].to_crs(native.crs).geometry)
                    block_stage.at[uid,'geometry']=candidate
                    method='2020 Census block dissolve'
                else:
                    fallback_units.append(uid)
                    candidate=restore_native(native.at[uid,'geometry'],g,native.crs,before.crs)
                    method='make_valid with exact source vertices'
                if candidate is None or candidate.geom_type not in ('Polygon','MultiPolygon') or not candidate.is_valid or candidate.area<=0:raise ValueError(f'Invalid repair {uid}')
                after.at[uid,'geometry']=candidate
                measured=gp.GeoSeries([candidate],crs=native.crs).to_crs(before.crs).iloc[0]
                record=dict(unit=uid,method=method,area_before=g.area,area_after=measured.area,perimeter_before=g.length,perimeter_after=measured.length)
                if use_blocks:record['blocks']=ids
                audit['attempts'].append(record)
            sys.path.insert(0,str(release))
            proto=json.loads((release/'protocol.json').read_text())
            refs=ctrl['reference_plans_current_first']
            assert refs
            a,oldmethod=scores(native,before,pts,refs,proto)
            final=projected(after)
            if not final.is_valid.all() or not (final.area>0).all():
                raise ValueError(f'Final scoring projection invalid for {list(final.index[~final.is_valid])}; source {after.crs}; final {final.crs}')
            b,newmethod=scores(after,final,pts,refs,proto)
            assert all(set(v)==set(proto['geographic_statistics']) for v in a.values())
            if any(oldmethod.values()) or any(newmethod.values()):
                raise ValueError('Direct protocol district union is undefined; enacted comparison requires review')
            changes,ok=compare(a,b)
            audit.update(before=a,after=b,relative_changes=changes,native_dissolve_fallback_before=oldmethod,native_dissolve_fallback_after=newmethod)
            if fallback_units and len(fallback_units)<len(bad):
                block_scores,fallback=scores(block_stage,projected(block_stage),pts,refs,proto)
                if any(fallback.values()):raise ValueError('Undefined reference for fallback-repair comparison')
                changes,ok=compare(block_scores,b)
                audit['fallback_only_relative_changes']=changes
            if fallback_units and not ok:
                candidate_file=report.with_suffix('.gpkg')
                after.loc[bad].to_file(candidate_file,layer='candidate_repairs')
                audit['failing_statistics']=[(ref,metric) for ref,metrics in changes.items() for metric,delta in metrics.items() if delta is None or delta>=.001]
                audit['candidate_file']=str(candidate_file)
                audit['candidate_sha256']=digest(candidate_file)
                raise ValueError('Enacted-map statistic change reaches threshold')
        except Exception as exc:
            audit.update(failed=list(bad),reason=str(exc))
    report.parent.mkdir(parents=True,exist_ok=True)
    report.write_text(json.dumps(audit,indent=2,allow_nan=False)+'\n')
    if audit['failed'] or not len(bad):return not audit['failed']
    dst.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dst.parent) as tmp:
        stage=Path(tmp)/'bundle';stage.mkdir()
        after.reset_index().to_file(stage/'units.gpkg',layer='units')
        for name in ctrl['files']:
            if name!='units.gpkg':(stage/name).symlink_to((src/name).resolve())
        (stage/'enacted-repair.json').write_bytes(report.read_bytes())
        for name in ['units.gpkg','enacted-repair.json']:ctrl['files'][name]=digest(stage/name)
        (stage/'controls.json').write_text(json.dumps(ctrl,indent=2)+'\n')
        stage.rename(dst)
    return True
