"""Build independent population-balanced starts on the validated Pennsylvania graph."""
import json
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory

import geopandas as gpd
import networkx as nx
import pandas as pd
from gerrychain import Graph
from gerrychain.tree import recursive_tree_part
from preflight import HERE, sha

SEEDS = (424201,424202,424203,424204)


def main():
    source=HERE/"paired-inputs/precincts.gpkg"
    assert sha(source)==json.loads((HERE/"paired-inputs/allocation.json").read_text())["dataset_sha256"]
    units=gpd.read_file(source,layer="precincts")
    with sqlite3.connect(source) as conn:
        edges=pd.read_sql("select unit_a,unit_b from validated_rook_edges order by unit_a,unit_b",conn)
    nodes=dict(zip(units.UNIQUE_ID,units.index))
    graph=Graph()
    graph.add_nodes_from((i,{"TOTPOP":int(pop)}) for i,pop in units.TOTPOP.items())
    graph.add_edges_from((nodes[a],nodes[b]) for a,b in edges.itertuples(index=False,name=None))
    ideal=units.TOTPOP.sum()/units.CONG_DIST.nunique()
    labels=sorted(units.CONG_DIST.unique().tolist())
    receipt={}
    for seed in SEEDS:
        random.seed(seed)
        start=recursive_tree_part(graph,labels,ideal,"TOTPOP",.001,node_repeats=2)
        assert set(start)==set(graph)
        col=f"START_{seed}"
        units[col]=units.index.map(start)
        groups=units.groupby(col)
        assert len(groups)==len(labels) and (groups.TOTPOP.sum()/ideal-1).abs().max()<=.001
        assert all(nx.is_connected(graph.subgraph(group.index)) for _,group in groups)
        receipt[col]=int(seed)
        print("Verified start",seed,flush=True)
    dest=HERE/"run-inputs"
    if dest.exists(): raise FileExistsError(dest)
    with TemporaryDirectory(dir=HERE) as temp:
        out=Path(temp)/"ready";out.mkdir()
        file=out/"precincts.gpkg"
        units.to_file(file,layer="precincts",index=False)
        with sqlite3.connect(file) as conn:
            edges.to_sql("validated_rook_edges",conn,index=False)
        (out/"starts.json").write_text(json.dumps({"source_sha256":sha(source),"sha256":sha(file),
            "start_seeds":receipt,"script_sha256":sha(Path(__file__))},indent=2)+"\n")
        out.rename(dest)


if __name__=="__main__":
    main()
