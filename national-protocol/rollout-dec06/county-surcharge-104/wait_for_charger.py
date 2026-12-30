"""Suspend this experiment while its required Mac charger is disconnected."""
import os
import plistlib
import signal
import subprocess
import sys
import time

pid=int(sys.argv[1])
def owned():
    result=subprocess.run(['ps','-p',str(pid),'-o','command='],capture_output=True,text=True)
    return result.returncode==0 and result.stdout.strip().endswith(' -Bu county_surcharge_pilot.py') and os.getpgid(pid)==pid

def power():
    battery=plistlib.loads(subprocess.check_output(['/usr/sbin/ioreg','-a','-r','-c','AppleSmartBattery']))[0]
    return bool(battery['ExternalConnected']),battery['CurrentCapacity']

paused=False
while owned():
    connected,capacity=power()
    if not connected and not paused:
        os.killpg(pid,signal.SIGSTOP)
        paused=True
        print(time.ctime(),'suspended sensitivity group; external power absent;',capacity,'%',flush=True)
    elif connected and paused:
        os.killpg(pid,signal.SIGCONT)
        paused=False
        print(time.ctime(),'resumed sensitivity group on external power;',capacity,'%',flush=True)
    time.sleep(15)
