"""Run one local preparation process subject to the production resource guard."""
import os
import shutil
import subprocess
import time
from tempfile import TemporaryFile
from mac_sweep import host_sample

def safe_command(argv,log,capture=False):
    _,swap=host_sample()
    time.sleep(1)
    level,new=host_sample()
    if level!=1 or new>swap or shutil.disk_usage(log.parent).free<100_000_000_000:
        raise RuntimeError('Waiting for normal pressure, stable swap and disk reserve')
    with log.open('ab') as f,TemporaryFile() as out:
        p=subprocess.Popen(argv,stdout=out if capture else f,stderr=f)
        try:
            while p.poll() is None:
                if host_sample()[0]!=1 or shutil.disk_usage(log.parent).free<100_000_000_000:
                    raise RuntimeError('Preparation shed by resource guard')
                time.sleep(.5)
        finally:
            if p.poll() is None:p.terminate();p.wait()
        out.seek(0)
        result=subprocess.CompletedProcess(argv,p.returncode,out.read() if capture else None)
        if not capture:result.check_returncode()
        return result
