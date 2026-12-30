"""Reconnect a supervisor to a recorded live stage after a controller-only reload."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'monitor-deps'))
import psutil


class InheritedStage:
    def __init__(self, process, receipt):
        self.process = process
        self.pid = process.pid
        self.receipt = receipt

    @classmethod
    def find(cls, pid, command, receipt):
        if not pid:
            return None
        try:
            proc = psutil.Process(pid)
            if proc.cmdline()[1:] == command[1:]:
                return cls(proc, receipt)
        except psutil.NoSuchProcess:
            pass
        return None

    def poll(self):
        try:
            if self.process.is_running() and self.process.status() != psutil.STATUS_ZOMBIE:
                return None
        except psutil.NoSuchProcess:
            pass
        return 0 if self.receipt.is_file() else 1

    def terminate(self):
        try:
            self.process.terminate()
            self.process.resume()
        except psutil.NoSuchProcess:
            pass

    def wait(self):
        self.process.wait()
