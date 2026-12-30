"""Build report-mode geography without modifying production state bundles."""
import json
import os
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas as gp
import networkx as nx
import numpy as np
import pandas as pd
import shapely

from bundles import edges
from gate_checks import inspect
from protocol import digest
from mac_sweep import host_sample
from surcharge_selection import powered

ROOT = Path(__file__).resolve().parent
N = ROOT.parent
PILOT = {'TX','NC','PA','RI','AL'}
ET = ZoneInfo('America/New_York')


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2)+'\n')
    tmp.replace(path)


def link(source, dest):
    if not dest.exists():
        os.link(source, dest)
    if digest(source) != digest(dest):
        raise ValueError(f'Conflicting input at {dest}')


def materialize(folder, cfg, out, block_shapes=None):
    state = cfg['state']
    screen = json.loads((folder/'baf-screen.json').read_text())
    if screen.get('extra_blocks'):
        raise ValueError('VTD source has blocks outside the PL roster')
    pts = pd.read_csv(folder/'residents.csv.gz', dtype={'block':str}).set_index('block',verify_integrity=True)
    pts['pl94_population'] = pts.population
    pts['county'] = pts.index.str[:5]
    with zipfile.ZipFile(next(folder.glob('BlockAssign_ST*.zip'))) as archive:
        if not screen['member']:
            pts['source_unit'] = 'BG-' + pts.index.str[:12]
            if state=='CA':pts['source_unit'] = pts.index.str[:12]
            source_basis = '2020 Census block groups; no state VTD file'
        else:
            vtd = pd.read_csv(archive.open(screen['member'][0]),sep='|',dtype=str).set_index('BLOCKID',verify_integrity=True)
            pts['source_unit'] = vtd.DISTRICT
            unknown = pts.source_unit.isna() | pts.source_unit.isin(screen.get('placeholder_codes',{}))
            if unknown.any():
                pts.loc[unknown,'source_unit'] = 'BG-' + pts.index[unknown].str[:12]
            source_basis = 'Census VTDs with whole-block group subdivisions for unmapped or placeholder areas'
    save(out/'unit-basis.json',dict(state=state,basis=source_basis,vtd_screen=screen,
         census_coverage=json.loads((folder/'overnight-vtd-coverage.json').read_text()),scope='report mode'))
    if state=='CA':
        with zipfile.ZipFile(next(folder.glob('state_PL94*Block_csv.zip'))) as archive:
            member, = [n for n in archive.namelist() if n.endswith('_Block.csv')]
            with archive.open(member) as f:
                adjusted = pd.read_csv(f, usecols=['BLOCK20','Population P2'], dtype={'BLOCK20':str}).set_index('BLOCK20',verify_integrity=True)
            pts['population'] = adjusted['Population P2']
        assert pts.population.sum()==json.loads((folder/'overnight-reference-audit.json').read_text())['adjusted_population']
    fields = []
    for field in ('cd120','cd119','cd118'):
        plan = pd.read_csv(folder/f'{field}-blocks.csv.gz',dtype=str).set_index('block',verify_integrity=True)
        assert plan.index.symmetric_difference(pts.index).empty
        labels = plan[field].reindex(pts.index)
        if not fields or not pts[fields[0]].equals(labels):
            pts[field] = labels
            fields.append(field)
        if len(fields)==2:
            break
    assert not pts[['source_unit','population',*fields]].isna().any().any()
    shape = next(folder.glob('tl_*_tabblock20.zip'))
    mapping = pd.Series(index=pts.index,dtype='object')
    records = []
    for county, group in pts.groupby('county'):
        frame = gp.read_file(block_shapes or shape, columns=['GEOID20','COUNTYFP20'], where=f"COUNTYFP20 = '{county[2:]}'").set_index('GEOID20',verify_integrity=True)
        if not frame.index.symmetric_difference(group.index).empty:
            raise ValueError(f'Census block roster mismatch in {county}')
        for key, part in group.groupby(['source_unit',*fields],sort=True):
            shapes = frame.loc[part.index].geometry.array
            poly = shapely.coverage_union_all(shapes)
            if not poly.is_valid:
                poly = shapely.union_all(shapes)
            components = shapely.get_parts(poly)
            if len(components)==1:
                assignments = np.zeros(len(part),dtype=int)
            else:
                indices, component = shapely.STRtree(components).query(shapely.point_on_surface(shapes),predicate='within')
                if len(np.unique(indices))!=len(part) or len(indices)!=len(part) or not shapely.covered_by(shapes[indices],components[component]).all():
                    # Keep indivisible multipart Census blocks intact. Compute rook
                    # components of whole blocks within the same county and plan labels.
                    pairs = shapely.STRtree(shapes).query(shapes,predicate='intersects')
                    graph = nx.Graph()
                    graph.add_nodes_from(range(len(shapes)))
                    for left,right in zip(*pairs):
                        if left < right and shapes[left].intersection(shapes[right]).length > 0:
                            graph.add_edge(left,right)
                    groups = sorted(nx.connected_components(graph),key=min)
                    assignments = np.empty(len(part),dtype=int)
                    components = []
                    for component_id, members in enumerate(groups):
                        positions=sorted(members)
                        assignments[positions]=component_id
                        components.append(shapely.union_all(shapes[positions]))
                    with (out/'whole-block-components.jsonl').open('a') as log:
                        print(json.dumps(dict(county=county,group=key,blocks=len(shapes),components=len(groups))),file=log)
                else:
                    assignments = np.empty(len(part),dtype=int)
                    assignments[indices] = component
            for i, polygon in enumerate(components):
                blocks = part.iloc[np.flatnonzero(assignments==i)]
                if blocks.empty:raise ValueError('Empty polygon component')
                uid = '|'.join([county,*key,min(blocks.index)])
                mapping.loc[blocks.index] = uid
                records.append(dict(unit_id=uid,county=county,population=int(blocks.population.sum()),
                                    pl94_population=int(blocks.pl94_population.sum()),geometry=polygon,**dict(zip(fields,key[1:]))))
    assert mapping.notna().all()
    units = gp.GeoDataFrame(records,crs=frame.crs).set_index('unit_id',verify_integrity=True).sort_index()
    units.to_file(out/'units.gpkg',layer='units')
    points = gp.GeoDataFrame({'point_id':pts.index,'unit_id':mapping,'population':pts.population},geometry=gp.points_from_xy(pts.lon,pts.lat),crs=4269)
    points.to_file(out/'points.gpkg',layer='points',index=False)
    adj = edges(units)
    adj.to_csv(out/'rook.csv',index=False)
    graph = nx.from_pandas_edgelist(adj,'left','right')
    graph.add_nodes_from(units.index)
    save(out/'components.json',[{'count':len(c),'representative':min(c),'population':int(units.loc[sorted(c)].population.sum())} for c in sorted(nx.connected_components(graph),key=len,reverse=True)])
    mapping.rename('unit_id').to_csv(out/'block_units.csv.gz')
    base = N/'pilot-data'/state
    ctrl = json.loads((base/'controls.json').read_text())
    for name in ctrl['files']:
        link(base/name,out/name)
    pins = [shape,next(folder.glob('BlockAssign_ST*.zip')),*(ROOT/f'{s}.zip' for s in fields)]
    save(out/'geography-sources.json',{p.name:json.loads(Path(str(p)+'.receipt.json').read_text()) for p in pins})
    source = json.loads((ROOT/'cd120.zip.receipt.json').read_text())['url']
    ctrl['sources']['plan_history'] = dict(url=source,file='geography-sources.json')
    ctrl['sources']['topology'] = dict(url=json.loads(Path(str(shape)+'.receipt.json').read_text())['url'],file='geography-sources.json')
    if state=='CA':
        units.population.rename('adjusted_population').to_csv(out/'adjusted_population.csv')
        archive = next(folder.glob('state_PL94*Block_csv.zip'))
        ctrl['sources']['adjusted_population'] = dict(url=json.loads(Path(str(archive)+'.receipt.json').read_text())['url'],file='adjusted_population.csv')
    ctrl.update(reference_plans_current_first=fields,mid_decade_redraw=len(fields)>1,verified_manual_edges=[],
                population_basis='official_prison_adjusted' if state=='CA' else 'PL94_171_2020',
                congressional_population_total=int(units.population.sum()))
    ctrl['files'] = {p.name:digest(p) for p in out.iterdir() if p.is_file() and p.name not in ('controls.json','report.json','hold.json')}
    save(out/'controls.json',ctrl)
    checks = inspect(cfg,out)
    save(out/'report.json',checks)
    return len(units),len(adj)


def run():
    states = [json.loads(p.read_text()) for p in (N/'states').glob('*.json') if p.stem not in PILOT]
    for cfg in sorted(states,key=lambda c:(c['state']!='CA',c['district_count'],c['state'])):
        if '--coverage' in sys.argv:
            screen=json.loads((ROOT/cfg['state']/'baf-screen.json').read_text())
            if cfg['state']=='CA' or not (screen['placeholder_codes'] if 'placeholder_codes' in screen else not screen['member']) and not screen.get('unlisted_blocks'):continue
        out = ROOT/cfg['state']/'overnight-geography'
        out.mkdir(exist_ok=True)
        if (out/'report.json').exists():continue
        hold = out/'hold.json'
        if hold.exists():
            reason = json.loads(hold.read_text())['reason']
            if reason.startswith('Census block roster mismatch') and not (out/'first-attempt.json').exists():
                hold.rename(out/'first-attempt.json')
            elif reason.startswith('Census VTD coverage requires review') and not (out/'first-vtd-screen.json').exists():
                hold.rename(out/'first-vtd-screen.json')
            else:continue
        while True:
            if datetime.now(ET)>=datetime(2026,12,8,8,30,tzinfo=ET):return
            pressure,previous = host_sample()
            time.sleep(2)
            level,swap = host_sample()
            if powered() and pressure==level==1 and swap<=previous and shutil.disk_usage(ROOT).free>105_000_000_000:break
            time.sleep(30)
        try:
            print(cfg['state'],'starting',flush=True)
            print(cfg['state'],materialize(out.parent,cfg,out),flush=True)
        except Exception as exc:
            save(out/'hold.json',{'state':cfg['state'],'error':type(exc).__name__,'reason':str(exc)})
            print(cfg['state'],'held',type(exc).__name__,str(exc)[:160],flush=True)


if __name__=='__main__':run()
