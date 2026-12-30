"""Build the isolated PA numeric sampler inputs; validate official threshold on original geometries."""
from pa_test_geography import build
from surcharge_selection import bundle
if __name__=='__main__':
    build(bundle('PA'))
