"""Coordinate one warning transition between the parallel and shared-slot supervisors."""
class MemoryRecovery:
    """Require a continuous safe ramp interval before releasing a memory hold."""
    def __init__(self):
        self.since = self.last = None

    def ready(self, now, interval, hold, eligible):
        if hold != 'memory warning' or not eligible:
            self.since = self.last = None
            return False
        if self.last is None or now - self.last > 10:
            self.since = now
        self.last = now
        return now - self.since >= interval


class PressureWarning:
    def __init__(self,already_active=False):
        self.active=already_active
        self.external_before=0
        self.monitor_until=None

    def observe(self,level,now,limit,stable,external,previous_external,own_workers):
        if level!=2:
            self.active=False
            self.monitor_until=None
            return limit,False
        if not self.active:
            self.active=True
            target=max(1,limit-1)
            self.external_before=max(external,previous_external)
            if self.external_before:
                # Idaho/California check pressure every three seconds. Account
                # for their retreat once the battery guard refreshes its sample.
                self.monitor_until=now+25
                return target,False
            return target,bool(own_workers)
        if self.monitor_until is not None:
            if external<self.external_before:
                self.monitor_until=None
            elif now>=self.monitor_until:
                self.monitor_until=None
                return limit,bool(own_workers)
        return limit,False
