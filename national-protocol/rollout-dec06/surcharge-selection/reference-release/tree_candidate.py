"""Match GerryChain 0.3.2's random-weight Kruskal traversal on a simple graph."""
import random
import networkx as nx
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import minimum_spanning_tree


class SparseTree:
    def __init__(self):
        self.graph = None

    def __call__(self, graph, region_surcharge=None):
        if region_surcharge:
            raise ValueError("Baseline tree only")
        if self.graph is not graph:
            self.graph = graph
            self.nodes = list(graph.nodes)
            ids = {n:i for i,n in enumerate(self.nodes)}
            self.edges = list(graph.edges(data=True))
            self.rows = np.array([ids[a] for a,b,d in self.edges], dtype=int)
            self.cols = np.array([ids[b] for a,b,d in self.edges], dtype=int)
            self.lookup = {(r,c):i for i,(r,c) in enumerate(zip(self.rows,self.cols))}
        weights = np.fromiter((random.random() for _ in self.edges),float,count=len(self.edges))
        for (_,_,attrs), w in zip(self.edges, weights):
            attrs["random_weight"] = float(w)
        if (weights==0).any() or len(np.unique(weights))!=len(weights):
            return nx.minimum_spanning_tree(graph, algorithm="kruskal",weight="random_weight")
        n = len(self.nodes)
        matrix = csr_matrix((weights,(self.rows,self.cols)),shape=(n,n))
        selected = minimum_spanning_tree(matrix).tocoo()
        tree = graph.__class__()
        tree.graph.update(graph.graph)
        tree.add_nodes_from(graph.nodes.items())
        # GerryChain's cut search depends on NetworkX neighbor insertion order.
        order = np.argsort(selected.data)
        tree.add_edges_from(self.edges[self.lookup[selected.row[i],selected.col[i]]] for i in order)
        return tree
