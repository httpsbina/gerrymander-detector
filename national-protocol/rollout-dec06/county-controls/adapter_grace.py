"""Power policy for work already in flight. New launches always require the adapter."""
class AdapterGrace:
    def __init__(self):
        self.missing_since = None

    def should_stop(self, connected, percent, now):
        if connected:
            self.missing_since = None
            return False
        if self.missing_since is None:
            self.missing_since = now
        return percent < 80 or now - self.missing_since >= 180
