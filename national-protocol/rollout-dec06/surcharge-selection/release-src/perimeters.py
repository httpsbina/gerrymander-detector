"""Area and perimeter of unions of fixed units under changing district assignments."""
from functools import lru_cache
import math

import networkx as nx
import numpy as np
import shapely


class DistrictShapes:
    def __init__(self, geometry):
        self.geometry = geometry
        # Inputs may contain area-bearing GeometryCollections after a validity repair.
        # Their line remnants contribute length differently from polygon boundaries.
        self.polygonal = np.isin(shapely.get_type_id(geometry), [3, 6]).all()
        if not self.polygonal:
            return
        tree = shapely.STRtree(geometry)
        contacts = []
        overlaps = nx.Graph()
        for start in range(0, len(geometry), 256):
            left, right = tree.query(geometry[start:start+256], predicate="intersects")
            left += start
            unique = left < right
            left, right = left[unique], right[unique]
            shared = shapely.intersection(geometry[left], geometry[right])
            areas, lengths = shapely.area(shared), shapely.length(shared)
            overlaps.add_edges_from(zip(left[areas > 0], right[areas > 0]))
            contacts.extend(zip(left[lengths > 0], right[lengths > 0], lengths[lengths > 0]))
        self.area, self.perimeter = shapely.area(geometry), shapely.length(geometry)
        self.component = np.arange(len(geometry))
        self.groups = {}
        for group in nx.connected_components(overlaps):
            key = min(group)
            self.groups[key] = np.array(sorted(group))
            self.component[self.groups[key]] = key

        ordinary, boundary = [], set()
        for a, b, length in contacts:
            ga, gb = self.component[a], self.component[b]
            if ga == gb:
                continue
            if ga in self.groups or gb in self.groups:
                boundary.add(tuple(sorted((ga, gb))))
            else:
                ordinary.append((a, b, length))
        self.left = np.array([a for a, _, _ in ordinary], dtype=int)
        self.right = np.array([b for _, b, _ in ordinary], dtype=int)
        self.shared = np.array([length for _, _, length in ordinary])
        self.boundary = sorted(boundary)
        self.singles = np.ones(len(geometry), dtype=bool)
        for members in self.groups.values():
            self.singles[members] = False

    @lru_cache(maxsize=1024)
    def union(self, members):
        if len(members) == 1:
            return self.geometry[members[0]]
        return shapely.union_all(self.geometry[list(members)])

    @lru_cache(maxsize=8192)
    def shared_length(self, left, right):
        return self.union(left).intersection(self.union(right)).length

    def compactness(self, labels, district):
        inside = labels == district
        if not self.polygonal:
            geom = self.union(tuple(np.flatnonzero(inside)))
            return 4*math.pi*geom.area/geom.length**2
        single = inside & self.singles
        area = self.area[single].sum()
        perimeter = self.perimeter[single].sum() - 2*self.shared[inside[self.left] & inside[self.right]].sum()
        active = {}
        for group, members in self.groups.items():
            selected = tuple(members[inside[members]])
            active[group] = selected
            if selected:
                geom = self.union(selected)
                area += geom.area
                perimeter += geom.length
        for a, b in self.boundary:
            left = active.get(a, (a,) if inside[a] else ())
            right = active.get(b, (b,) if inside[b] else ())
            if left and right:
                perimeter -= 2*self.shared_length(left, right)
        return 4*math.pi*area/perimeter**2
