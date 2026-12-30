import unittest
import pandas as pd
from registration_zero import apply


class RegistrationZero(unittest.TestCase):
    def test_source_and_election_scope(self):
        blocks=pd.DataFrame({'population':[3]*5,'d':[None,None,None,None,1.],'r':[None]*5,'older':[None]*5},index=list('abcde'))
        new,ledger=apply(blocks,pd.Series([2],index=['b']),pd.Series([1],index=['c']),pd.Index(['d']),['d','r'])
        self.assertEqual(ledger,['a'])
        self.assertEqual(new.at['a','d'],0)
        self.assertTrue(new.older.isna().all())
        self.assertEqual(new.at['e','d'],1.)
        self.assertTrue(blocks.loc['a',['d','r']].isna().all())
