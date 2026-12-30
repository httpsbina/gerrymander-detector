"""Collect independent enrollment failures, including checks with missing prerequisites."""
import json
import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely

from protocol import P, digest, reconcile_population, raw_blocks, validate_roster, validate_unit_mapping, county_calibration, whole


def inspect(cfg,root):
    checks={}
    def check(name,fn,*deps):
        unavailable=[key for key in deps if checks[key]["status"]!="pass"]
        if unavailable:
            checks[name]=dict(status="unavailable",dependencies=unavailable)
            return
        try:
            result=fn()
        except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError) as exc:
            checks[name]=dict(status="fail",reason=str(exc))
            return
        checks[name]=dict(status="pass")
        return result

    def require(ok,message):
        if not ok:raise ValueError(message)

    def read_controls():
        data=json.loads((root/"controls.json").read_text())
        if not isinstance(data,dict) or not isinstance(data.get("files"),dict):
            raise ValueError("Controls require a file-hash inventory")
        return data
    check("config_fields",lambda:require(set(cfg)-{"reference_exceptions"}=={"state","district_count","units","county_column","manual_edges","reference_plans","population_source"},"Unexpected state config fields"))
    ctrl=check("controls",read_controls)
    units=check("units",lambda:gpd.read_file(root/cfg["units"],layer="units").set_index("unit_id",verify_integrity=True))
    pts=check("points",lambda:gpd.read_file(root/"points.gpkg",layer="points").set_index("point_id",verify_integrity=True))
    edges=check("rook",lambda:pd.read_csv(root/"rook.csv",dtype=str))
    files=(ctrl or {}).get("files",{})
    for name,pin in files.items():
        check("hash/"+name,lambda:require(digest(root/name)==pin,"SHA-256 mismatch"))
    for key in ("census","resident_blocks","block_votes","county_returns","plan_history","topology",*P["elections"]):
        def evidence():
            src=ctrl["sources"][key]
            require(src["url"].startswith("https://") and src["file"] in files,"Unpinned evidence")
        check("source/"+key,evidence,"controls")
    for name in [cfg["units"],"rook.csv","points.gpkg"]:
        check("pin/"+name,lambda:require(name in files,"Missing from source inventory"),"controls")
    check("identifiers",lambda:require(all(isinstance(v,str) and v for v in units.index)
          and units[cfg["county_column"]].notna().all(),"Incomplete unit/county identifiers"),"units")
    check("unit_geometry",lambda:require(units.crs is not None and units.geometry.is_valid.all()
          and (shapely.area(units.geometry.array)>0).all(),"Invalid unit geometry or CRS"),"units")
    check("population",lambda:reconcile_population(cfg,ctrl,units,root),"controls","units")
    blocks=check("raw_blocks",lambda:raw_blocks(ctrl,root),"source/block_votes")
    check("block_population",lambda:validate_roster(ctrl,root,blocks),"raw_blocks","source/resident_blocks")
    check("unit_mapping",lambda:validate_unit_mapping(cfg,ctrl,units,blocks),"raw_blocks","units")
    check("county_votes",lambda:county_calibration(ctrl,root,blocks),"raw_blocks","source/county_returns")
    def graph_check():
        graph=nx.Graph()
        graph.add_nodes_from(units.index)
        manual=cfg["manual_edges"]
        for a,b in [*edges[["left","right"]].itertuples(index=False,name=None),
                    *((e["left"],e["right"]) for e in manual)]:
            require(a in graph and b in graph and a!=b and not graph.has_edge(a,b),"Invalid or duplicated adjacency")
            graph.add_edge(a,b)
        require(all(e["evidence"] for e in manual),"Missing manual-edge evidence")
        return graph
    graph=check("edges",graph_check,"units","rook")
    check("connected",lambda:require(nx.is_connected(graph),"Disconnected unit graph"),"edges")
    def history():
        refs=ctrl["reference_plans_current_first"]
        require(ctrl["state"]==cfg["state"] and refs and len(set(refs))==len(refs)
                and ctrl["mid_decade_redraw"]==(len(refs)>1) and ctrl["verified_manual_edges"]==cfg["manual_edges"]
                and (cfg["reference_plans"]==refs or cfg["reference_plans"]==["@current","@prior_if_redrawn"]),
                "Reference inventory or manual-edge history differs")
    check("reference_history",history,"controls")
    refs=cfg["reference_plans"]
    if refs==["@current","@prior_if_redrawn"]:refs=(ctrl or {}).get("reference_plans_current_first",[])
    for ref in refs:
        key="assignment/"+ref
        from reference_roster import reference_rosters
        def verify_assignment():
            defined, _ = reference_rosters(units,ref,ctrl,root,cfg["district_count"])
            excluded = blocks.loc[~blocks.unit_id.isin(defined.index)]
            fields = ["population", *(race+"_"+party for race in P["elections"] for party in ("D","R"))]
            require(excluded[fields].eq(0).all().all(),"Unassigned blocks carry population or votes")
            return defined
        defined = check(key,verify_assignment,"units","raw_blocks")
        def deviation():
            totals=defined.groupby(ref).population.sum()
            ideal=units.population.sum()/cfg["district_count"]
            require(ideal>0,"Invalid ideal population")
            return float((totals/ideal-1).abs().max())
        dev=check("reference_deviation/"+ref,deviation,key)
        if dev is not None:checks["reference_deviation/"+ref]["maximum"]=dev
        from protocol import reference_warnings
        warnings=check("contiguity/"+ref,lambda:reference_warnings(graph,defined,ref,cfg.get("reference_exceptions",[])),"edges",key)
        for warning in warnings or []:
            field="reference_split_warnings" if "component_hashes" in warning else "point_contact_warnings"
            checks["contiguity/"+ref].setdefault(field,[]).append(warning)
    def support():
        require(pts.crs is not None and pts.geom_type.eq("Point").all() and whole(pts.population)
                and pts.unit_id.isin(units.index).all(),"Invalid population point support")
        require(np.array_equal(pts.groupby("unit_id").population.sum().reindex(units.index,fill_value=0),
                               units.population),"Point population differs from units")
    check("population_points",support,"units","points")
    def spread():
        positive=pts.loc[pts.population>0].geometry
        require(positive.nunique()>1,"Resident population has zero spatial spread")
    check("population_spread",spread,"points")
    return checks
