"""Repair projected topology while preserving original shared boundary coordinates."""
import geopandas as gp
import numpy as np
import shapely
from shapely.geometry import Polygon,MultiPolygon
from repair_geometry import polygons

def restore_native(native, projected, native_crs, projected_crs):
    # A projection round trip of unchanged boundary vertices can open artificial
    # cracks in a district union. Restore their exact source coordinates.
    lookup=dict(zip(map(tuple,shapely.get_coordinates(projected)),map(tuple,shapely.get_coordinates(native)),strict=True))
    valid=polygons(shapely.make_valid(projected))
    native_candidate=gp.GeoSeries([valid],crs=projected_crs).to_crs(native_crs).iloc[0]
    coords=shapely.get_coordinates(native_candidate)
    original_coords=shapely.get_coordinates(valid)
    for i,point in enumerate(original_coords):
        if tuple(point) in lookup:coords[i]=lookup[tuple(point)]
    result=shapely.set_coordinates(native_candidate,coords)
    if result.is_valid and gp.GeoSeries([result],crs=native_crs).to_crs(projected_crs).is_valid.iloc[0]:
        return result
    # Discard only sub-square-millimetre interior slivers in the projected
    # repair that cannot survive storing the newly introduced intersection.
    parts=[]
    for native_part,projected_part in zip(shapely.get_parts(result),shapely.get_parts(valid),strict=True):
        holes=[ring for ring,projected_ring in zip(native_part.interiors,projected_part.interiors,strict=True) if Polygon(projected_ring).area>=1e-6]
        parts.append(Polygon(native_part.exterior,holes))
    return parts[0] if len(parts)==1 else MultiPolygon(parts)
