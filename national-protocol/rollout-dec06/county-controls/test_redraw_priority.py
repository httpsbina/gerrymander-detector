import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from redraw_priority import ordered_slots, reference_plans

class RedrawPriorityTest(TestCase):
    def test_resolved_inventory(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'gate.json'
            for checks in [{'assignment/current':{'status':'pass'}},
                           {'assignment/current':{'status':'pass'},'assignment/prior':{'status':'pass'}}]:
                for wrapped in (True, False):
                    path.write_text(json.dumps({'checks':checks} if wrapped else checks))
                    reference_plans.cache_clear()
                    self.assertEqual(len(reference_plans(path,path.stat().st_mtime_ns)),len(checks))

    def test_rotation_preserves_constrained_slots(self):
        tasks=[('WA','baseline'),('RI','counties'),('OH','baseline'),('CT','baseline'),('FL','baseline')]
        self.assertEqual(ordered_slots(tasks,['FL','OH','WA']),
                         [('FL','baseline'),('RI','counties'),('OH','baseline'),('WA','baseline')])
