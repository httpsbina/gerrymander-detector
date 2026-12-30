"""Stream block resident counts and internal points from the state PL geography record."""
from pathlib import Path
from zipfile import ZipFile
import gzip,csv,io,json,sys,hashlib
ROOT=Path(__file__).resolve().parent
def stage(state):
    p=ROOT/state
    with ZipFile(p/(state.lower()+'2020.pl.zip')) as z:
        with z.open(state.lower()+'000012020.pl') as f: header=f.readline().split(b'|')
        assert header[4]==b'0000001'
        state_p1=int(header[5])
        total=n=0
        tmp=p/'residents.tmp'
        with z.open(state.lower()+'geo2020.pl') as f,gzip.open(tmp,'wt') as out:
            out.write('block,population,lat,lon\n')
            for line in f:
                a=line.split(b'|')
                if a[2]!=b'750':continue
                block,pop,lat,lon=[a[i].decode('ascii') for i in (9,90,92,93)]
                assert len(block)==15 and block.isdigit()
                out.write(f'{block},{pop},{lat},{lon}\n')
                n+=1;total+=int(pop)
        assert total==state_p1 and n>0,(state,n,total,state_p1)
        tmp.replace(p/'residents.csv.gz')
        (p/'census.csv').write_text(f'state,P1_001N\n{state},{state_p1}\n')
        print(state,n,total,flush=True)
if __name__=='__main__':
    for state in sys.argv[1:]:stage(state)
