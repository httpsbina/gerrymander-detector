import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import parallel_pilot as pool


class ChainDispatchTests(unittest.TestCase):
    def test_battery_floor_and_launch_guards(self):
        for pct in (51,79,80,100):
            self.assertTrue(pool.launch_ok('battery',pct,1,0,0))
        for pct in (0,49,50,101):
            self.assertFalse(pool.sampling_power('battery',pct))
        self.assertTrue(pool.launch_ok('adapter',40,1,0,0))
        for args in [('battery',50,1,0,0),('battery',84,2,0,0),
                     ('battery',84,1,1,0),('battery',84,1,0,None),
                     ('hold',84,1,0,0),('adapter',84,2,0,0)]:
            self.assertFalse(pool.launch_ok(*args))

    def test_one_time_december_extension(self):
        from datetime import datetime, timezone
        for day, hour, minute, expected in [
            (16, 22, 48, 12), (16, 22, 49, 15), (17, 9, 0, 15),
            (17, 10, 29, 15), (17, 10, 30, 12), (17, 23, 0, 15), (18, 9, 0, 12),
            (18, 12, 27, 12), (18, 12, 28, 15), (18, 23, 0, 15), (19, 9, 0, 12)
        ]:
            instant = datetime(2026, 12, day, hour, minute, tzinfo=pool.EASTERN)
            self.assertEqual(pool.worker_ceiling(instant.astimezone(timezone.utc)), expected)

    def test_lagging_chain_and_checkpoint_barrier(self):
        with TemporaryDirectory() as temp, patch.object(pool,'BASE',Path(temp)), patch.object(pool,'schedule',return_value=[1000]):
            root=Path(temp)/'CA'/'baseline'
            def commit(i,step):
                path=root/f'chain-{i}/{step:08d}/receipt.json'
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text('{}')
            for i,h in enumerate([1000,900,800,700,600,500,400,300]):commit(i,h)
            running={('CA','baseline',7,1000)}
            self.assertEqual(pool.pending('CA','baseline',running),('CA','baseline',6,1000))
            for i in range(8):commit(i,1000)
            self.assertIsNone(pool.pending('CA','baseline',running))
            self.assertEqual(pool.pending('CA','baseline',{}),('CA','baseline',None,1000))

    def test_balance_uses_feasibility_before_baselines(self):
        job=('CA','baseline',6,34500)
        tx=('TX','baseline',2,51800)
        trial=('LA','feasibility',1,3000)
        self.assertEqual(pool.yield_slot(job,{'CA':4,'TX':6},[trial,tx]),trial)
        self.assertEqual(pool.yield_slot(job,{'CA':4,'TX':6},[tx]),tx)
        self.assertIsNone(pool.yield_slot(job,{'CA':5,'TX':6},[tx]))

    def test_eastern_ceiling_in_both_seasons(self):
        from datetime import datetime, timezone
        for month,offset in [(1,5),(7,4)]:
            for hour,minute,expected in [(8,59,15),(9,0,12),(22,59,12),(23,0,15)]:
                instant=datetime(2026,month,10,hour,minute,tzinfo=pool.EASTERN)
                self.assertEqual(instant.utcoffset().total_seconds(),-offset*3600)
                self.assertEqual(pool.worker_ceiling(instant.astimezone(timezone.utc)),expected)
