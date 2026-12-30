"""Polygon extraction for unit repairs and the enacted-map screen command line."""
import argparse,hashlib,json,os
from pathlib import Path
from tempfile import TemporaryDirectory
import geopandas as gpd
import shapely
from shapely.ops import unary_union
def polygons(g):
    if g.geom_type in ('Polygon','MultiPolygon'):return g
    parts=[polygons(part) for part in getattr(g,'geoms',())]
    return unary_union([v for v in parts if v is not None]) if any(v is not None for v in parts) else None
def repair(src,dst,report):
    from enacted_repair import repair as screen
    return screen(src,dst,report)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('source',type=Path);parser.add_argument('dest',type=Path);parser.add_argument('report',type=Path)
    args=parser.parse_args();raise SystemExit(0 if repair(args.source,args.dest,args.report) else 1)
