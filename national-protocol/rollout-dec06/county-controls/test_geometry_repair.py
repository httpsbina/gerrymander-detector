"""Regression checks for projected repairs and fail-closed enrollment."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import geopandas as gpd
from shapely.geometry import Polygon
from geometry_screened_gate import gate_command
from enacted_repair import compare

class GeometryGateTests(unittest.TestCase):
    def gate(self,directory,shapes):
        base=Path(directory)
        root=base/'inputs'
        src=root/'PA'
        src.mkdir(parents=True)
        units=gpd.GeoDataFrame({'unit_id':[str(i) for i in range(len(shapes))]},geometry=shapes,crs='EPSG:4326')
        geo=src/'units.gpkg'
        units.to_file(geo,layer='units')
        (src/'controls.json').write_text(json.dumps({'files':{'units.gpkg':hashlib.sha256(geo.read_bytes()).hexdigest()}}))
        with patch('geometry_screened_gate.HERE',base):
            result=gate_command(base/'release','PA','baseline',root,base/'runs')
        return result
    def test_valid_geometry_preserves_input_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=self.gate(tmp,[Polygon([(0,0),(1,0),(1,1),(0,1)])])
            self.assertEqual(result[-2],str(Path(tmp)/'inputs'))
    def test_self_crossing_polygon_blocks_enrollment(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=self.gate(tmp,[Polygon([(0,0),(1,1),(1,0),(0,1)])])
            check=result['checks']['geometry_repair']
            self.assertEqual(check['status'],'fail')
            self.assertEqual(check['failed'],['0'])
            self.assertFalse((Path(tmp)/'runs').exists())

class EnactedThresholdTests(unittest.TestCase):
    def test_exact_boundary_fails_even_when_another_map_passes(self):
        before={'current':{'metric':1000},'previous':{'metric':1000}}
        after={'current':{'metric':1000},'previous':{'metric':999}}
        self.assertFalse(compare(before,after)[1])
        after['previous']['metric']=999.1
        self.assertTrue(compare(before,after)[1])

    def test_zero_reference_requires_exact_agreement(self):
        self.assertTrue(compare({'map':{'metric':0}},{'map':{'metric':0}})[1])
        self.assertFalse(compare({'map':{'metric':0}},{'map':{'metric':.01}})[1])
