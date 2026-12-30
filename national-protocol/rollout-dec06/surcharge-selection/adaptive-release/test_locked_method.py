import unittest
from locked_method import select
from protocol import P

class Selection(unittest.TestCase):
    def rows(self, last, winner=None):
        result=[]
        for w in P['county_tree_weights']:
            if w>last:break
            states=P['prior_completed_selection_states'].get(str(w),P['selection_states'])
            for state in states:
                result.append(dict(state=state,weight=w,retained=20000,
                                   both=999 if state=='NC' and w!=winner else 1000,
                                   chains=[f'{state}-{w}-{i}' for i in range(8)]))
        return result
    def test_sequential_selection(self):
        for weight in (0.75,1.0,1.5):
            self.assertEqual(select(self.rows(weight,weight)),weight)
        self.assertIsNone(select(self.rows(1.5)))
    def test_incomplete_evidence(self):
        rows=self.rows(0.75,0.75)
        with self.assertRaises(ValueError):select(rows[:-1])
        with self.assertRaises(ValueError):select(self.rows(1.5,1.0))
        rows[0]['chains']=['same']*8
        with self.assertRaises(ValueError):select(rows)
