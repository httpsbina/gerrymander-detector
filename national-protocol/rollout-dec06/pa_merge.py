"""Coarsen official units cut by a Census parent, only within one contiguous county and district."""
import pandas as pd,networkx as nx,geopandas as gp,shapely,json
def coarsen(u,m,base,p,cfg):
    children=pd.read_csv(base/'block_to_unit.csv',dtype={'GEOID20':str})
    children['parent']=children.GEOID20.str[:15]
    g=nx.Graph()
    for _,rows in children[children.parent.duplicated(keep=False)].groupby('parent'):
        ids=sorted(set(rows.UNIQUE_ID))
        g.add_edges_from(zip(ids,ids[1:]))
    old=pd.read_csv(base/'rook_edges.csv',dtype=str)
    adj=nx.from_pandas_edgelist(old,*old.columns)
    mapping={k:k for k in u.index};groups=[]
    endpoints=set(v for e in cfg['manual_edges'] for k,v in e.items() if k in ('left','right'))
    for group in nx.connected_components(g):
        members=sorted(group)
        rows=u.loc[members];assert rows.Carter.nunique()==rows.county.nunique()==1
        assert nx.is_connected(adj.subgraph(group)),members
        assert len(group&endpoints)<=1,members
        label=next(iter(group&endpoints)) if group&endpoints else '+'.join(members)
        mapping.update(dict.fromkeys(members,label))
        groups.append(members)
    u=u.assign(new_id=u.index.map(mapping)).dissolve(by='new_id',aggfunc={'population':'sum','county':'first','Carter':'first'})
    u.index.name='unit_id'
    children['unit_id']=children.UNIQUE_ID.map(mapping)
    assert children.groupby('parent').unit_id.nunique().max()==1
    m=children.groupby('parent').unit_id.first()
    e=old.apply(lambda col:col.map(mapping))
    pairs={tuple(sorted(r)) for r in e.itertuples(index=False,name=None) if r[0]!=r[1]}
    e=pd.DataFrame(sorted(pairs),columns=['left','right'])
    (p/'whole-block-coarsening.json').write_text(json.dumps({'groups':groups,'source_units':len(mapping),'final_units':len(u),'split_parents':int(children.loc[children.parent.duplicated(False),'parent'].nunique())},indent=2))
    return u,m,e
