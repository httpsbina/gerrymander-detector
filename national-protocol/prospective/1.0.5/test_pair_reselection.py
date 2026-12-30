import random
import unittest
from functools import partial

from gerrychain import Graph, Partition
from gerrychain.proposals import recom
from gerrychain.tree import bipartition_tree, ReselectException
from pair_reselection import propose, AllAdjacentPairsExhausted


class ReselectionTests(unittest.TestCase):
    def setUp(self):
        graph = Graph()
        graph.add_edges_from((i,i+1) for i in range(5))
        for i in graph:graph.nodes[i]['population']=1
        self.p=Partition(graph,{i:i//2 for i in graph})
        self.args=('population',2,.001,1)

    def test_unchanged_path_and_rng(self):
        for seed in range(25):
            random.seed(seed)
            first=recom(self.p,*self.args,method=bipartition_tree)
            rng=random.getstate()
            random.seed(seed)
            second=propose(recom,self.p,self.args,{'method':bipartition_tree},self.fail)
            self.assertEqual(first.assignment.mapping,second.assignment.mapping)
            self.assertEqual(rng,random.getstate())

    def test_native_reselect_and_adjacent_exhaustion(self):
        for fail_all in (False, True):
            calls=[]
            seen=[]
            def cut(g,*args,**kwargs):
                self.assertTrue(kwargs['allow_pair_reselection'])
                calls.append(tuple(sorted(set(self.p.assignment[i] for i in g))))
                if len(calls)==1 or fail_all:raise ReselectException()
                return bipartition_tree(g,*args,**kwargs)
            def record(pair,exhausted):seen.append((pair,exhausted))
            if fail_all:
                with self.assertRaises(AllAdjacentPairsExhausted):
                    propose(recom,self.p,self.args,{'method':cut},record)
                self.assertTrue(seen[-1][1])
            else:
                propose(recom,self.p,self.args,{'method':cut},record)
                self.assertEqual(seen,[(calls[0],False)])
            self.assertEqual(len(set(calls)),2)
