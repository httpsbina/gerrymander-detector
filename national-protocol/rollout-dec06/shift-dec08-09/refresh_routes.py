"""Reserve worker startup until live stages finish, then reload the idle scheduler."""
import fcntl,json,os,subprocess,sys,time
from pathlib import Path
here=Path(__file__).resolve().parent.parent/'county-controls'
sys.path.insert(0,str(here))
from analysis_slot import acquire
from datetime import datetime,timedelta,timezone
deadline=datetime(2026,12,9,12,30,tzinfo=timezone.utc)
with (here/'route-refresh.lock').open('a') as guard:
    fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    assert all((here/'mmap-bundles'/s/'baseline-verified.json').exists() for s in ('HI','FL'))
    slot=acquire()
    if slot is None:raise SystemExit('Startup slot occupied; retry after verification')
    with slot:
        start=time.monotonic()
        print('Waiting for active workers to finish their committed stages',flush=True)
        while datetime.now(timezone.utc)<deadline and time.monotonic()-start<3600:
            live=json.loads((here/'parallel-status.json').read_text())
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(live['time'])).total_seconds()
            if age>45:raise SystemExit('Stale scheduler status')
            if not live['workers']:break
            time.sleep(5)
        else:raise SystemExit('Drain deadline reached; releasing startup slot')
        print('No active parallel workers; invoking idle-only scheduler reload',flush=True)
        # Keep the startup lock across exec until the old scheduler is gone. The
        # new scheduler must release it at exec, so use a parent and observe PID.
        lock=here.parents[1]/'pilot-queue/parallel-pilot.lock'
        def owner():
            result=subprocess.run(['/usr/sbin/lsof','-t',str(lock)],text=True,capture_output=True)
            return result.stdout.strip()
        previous=owner()
        assert previous and previous.isdigit()
        target=subprocess.Popen([sys.executable,'-Bu',str(here/'reload_idle_ramp.py')])
        for _ in range(100):
            if target.poll() is not None:raise SystemExit(f'Reload exited {target.returncode}')
            if owner()==str(target.pid):break
            time.sleep(.2)
        else:raise SystemExit('Could not verify new scheduler lock owner')
        print('New scheduler owns lock',target.pid,flush=True)
