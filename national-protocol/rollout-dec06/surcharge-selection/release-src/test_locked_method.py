import unittest
from locked_method import select
from protocol import P

class Selection(unittest.TestCase):
    def rows(self):
        return [dict(state=s,weight=w,retained=20000,both=1000,chains=[f'{s}-{w}-{i}' for i in range(8)]) for s in P['selection_states'] for w in P['county_tree_weights']]
    def test_boundary_and_smallest(self):
        rows=self.rows()
        self.assertEqual(select(rows),0.5)
        rows[0]['both']=999
        self.assertEqual(select(rows),0.75)
        rows[1]['both']=0
        self.assertIsNone(select(rows))
    def test_missing_cell_and_chain(self):
        rows=self.rows()
        with self.assertRaises(ValueError):select(rows[:-1])
        rows[0]['chains']=['a']*8
        with self.assertRaises(ValueError):select(rows)
