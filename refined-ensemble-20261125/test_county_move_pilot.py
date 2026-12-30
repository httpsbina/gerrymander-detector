import random
import unittest
from unittest.mock import patch

from gerrychain import Graph, Partition
from gerrychain.constraints import contiguous
import networkx as nx

from county_move_pilot import split_set, triple_proposal
from gerrychain.tree import ReselectException


class CountyMoveTest(unittest.TestCase):
    def setUp(self):
        lattice = nx.grid_2d_graph(4, 4)
        nx.set_node_attributes(lattice, 1, "TOTPOP")
        nx.set_node_attributes(lattice, {n: n[0] // 2 for n in lattice}, "COUNTY_FIPS")
        self.start = Partition(Graph.from_networkx(lattice), {n: n[0] for n in lattice})

    def test_triple_preserves_balance_contiguity_and_unselected_district(self):
        random.seed(127)
        changed = False
        for _ in range(20):
            result = triple_proposal(self.start, 4)
            changed |= result.assignment.mapping != self.start.assignment.mapping
            self.assertEqual(set(result.assignment), set(self.start.assignment))
            self.assertEqual([len(part) for part in result.parts.values()], [4] * 4)
            self.assertTrue(contiguous(result))
            self.assertTrue(any(nodes == result.parts[label] for label, nodes in self.start.parts.items()))
        self.assertTrue(changed)

    def test_no_balanced_triple_is_a_hold(self):
        with patch("county_move_pilot.recursive_tree_part", side_effect=ReselectException):
            self.assertIs(triple_proposal(self.start, 4), self.start)

    def test_split_set_uses_only_supplied_populated_units(self):
        labels = {0: 1, 1: 2, 2: 2, 3: 3}
        self.assertEqual(split_set(labels, [(0, "A"), (1, "A"), (2, "B")]), {"A"})
