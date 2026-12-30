"""Verify RNG consumption and traversal order, including sparse zero and tie cases."""
import random
import unittest
from unittest.mock import patch

from gerrychain import Graph
from gerrychain.tree import random_spanning_tree
from tree_candidate import SparseTree


class TreeParityTests(unittest.TestCase):
    def test_weights_and_order(self):
        graph=Graph()
        graph.add_nodes_from((n,{"population":i+1}) for i,n in enumerate([12,8,2,5,3]))
        graph.add_edges_from([(12,8),(8,2),(2,5),(5,3),(3,12),(12,2),(8,3)])
        for draws in ([.7,.2,.1,.8,.4,.3,.9],[0.,.7,.8,.5,.2,.1,.9],[.1]*7):
            trees=[]
            for make in (random_spanning_tree,SparseTree()):
                with patch.object(random,"random",side_effect=draws) as sample:
                    tree=make(graph)
                    self.assertEqual(sample.call_count,len(draws))
                    trees.append((list(tree.nodes(data=True)),list(tree.edges(data=True)),
                                  [list(tree.neighbors(n)) for n in tree]))
            self.assertEqual(trees[0],trees[1])

    def test_pressure_sample(self):
        from mac_sweep import host_sample
        response="kern.memorystatus_vm_pressure_level: 2\nvm.swapusage: total = 8.00G  used = 1.50G  free = 6.50G"
        with patch("subprocess.check_output",return_value=response):
            self.assertEqual(host_sample(),(2,1610612736))

    def test_worker_selection(self):
        from mac_sweep import WINDOW, select_workers
        rows=[dict(workers=n, policy="pressure-v1", peak_pressure=level, seconds=WINDOW, steps_per_hour=rate)
              for n,level,rate in [(6,1,100),(12,1,170),(15,2,200)]]
        self.assertEqual(select_workers(rows),12)
        self.assertIsNone(select_workers(rows[-1:]))
