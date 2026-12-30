import unittest
import numpy as np
import pandas as pd
from documented_placement import place, apply_records

class Placement(unittest.TestCase):
    def test_joint_room_and_overage(self):
        x=np.array([[1.,1.],[2.,2.],[2.,3.]])
        p,f=place(x,np.array([6.,3.,20.]),x.sum(axis=1),np.array([True,True,False]),np.array([4.,4.]))
        np.testing.assert_allclose(p,[[2,2],[0,0],[0,0]])
        np.testing.assert_allclose(f,[[0,0],[0,0],[2,2]])
        with self.assertRaises(ValueError):
            place(x,np.array([6.,3.,6.]),x.sum(axis=1),np.array([True,True,False]),np.array([4.,4.]))

    def test_plain_county(self):
        b=pd.DataFrame(dict(county=['a','a'],race_D=[2.,6.],race_R=[3.,1.]))
        r=pd.DataFrame([dict(county='a',contest='race',kind='county_only',D=4,R=-2,evidence='canvass')])
        y,_=apply_records(b,r,pd.DataFrame(),['race_D','race_R'])
        np.testing.assert_allclose(y[['race_D','race_R']],[[3,1.5],[9,.5]])
