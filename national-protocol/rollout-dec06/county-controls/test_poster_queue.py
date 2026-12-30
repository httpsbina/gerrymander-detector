import unittest
from datetime import datetime
import parallel_pilot as pool
import poster_queue as p

class TestPoster(unittest.TestCase):
    def test_cutoff(self):
        self.assertEqual(pool.worker_ceiling(datetime(2027,1,2,12,tzinfo=p.ET)),20)
        self.assertEqual(pool.worker_ceiling(datetime(2027,1,3,9,tzinfo=p.ET)),12)
        self.assertFalse(p.active(datetime(2027,1,3,9,tzinfo=p.ET)))
    def test_allocations(self):
        for skip,expected in [((),[8,4,3,0,0,0,0]),(('CA',),[0,4,4,4,3,0,0]),
                              (('CA','OH','TX'),[0,4,0,4,0,3,4])]:
            busy=set()
            def candidate(st):
                if st in skip:return None
                return (st,'compactness' if st in ('TX','NC','AL') else 'baseline',len(busy),100)
            for _ in range(15):busy.add(p.select(busy,candidate))
            self.assertEqual([sum(k[0] in group for k in busy) for group in p.GROUPS],expected)
            self.assertEqual(sum(k[0]=='UT' for k in busy),2)
    def test_reassignment(self):
        jobs=[('CA','baseline',i,100) for i in range(8)]+[('TX','compactness',i,100) for i in range(7)]
        self.assertEqual(len(p.donors(jobs,15,('UT','baseline',0,100))),4)
        self.assertFalse(p.allowed(('CA','counties',0,100)))
        self.assertFalse(p.allowed(('NY','baseline',0,100)))
        self.assertTrue(p.allowed(('TN','feasibility',0,3000)))
    def test_dispatch_before_confirmation(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as path, patch.object(pool,'HERE',Path(path)), \
                patch.object(pool,'BASE',Path(path)), patch.object(pool,'frozen_baseline',return_value=False), \
                patch.object(pool,'schedule',return_value=[2000]):
            for st in ['CA','UT','TN','OH']:
                folder=Path(path)/'mmap-bundles'/st
                folder.mkdir(parents=True)
                (folder/'baseline-verified.json').touch()
            busy=set()
            for _ in range(15):
                key=pool.ncrc_job(busy,set(),set())
                self.assertTrue(p.allowed(key))
                busy.add(key)
            self.assertEqual(len(busy),15)
            self.assertEqual([sum(k[0]==s for k in busy) for s in ['CA','UT','TN','OH']],[8,2,2,3])

    def test_florida_inherits_only_four_slots_after_ohio_freeze(self):
        busy=[]
        def candidate(st):
            if st in ('CA','OH'):return None
            return (st,'baseline' if st=='FL' else 'compactness',sum(k[0]==st for k in busy),100)
        for _ in range(15):
            busy.append(p.select(busy,candidate,ohio_frozen=True))
        self.assertEqual([sum(k[0] in group for k in busy) for group in p.GROUPS],[0,4,0,4,3,0,4])
        self.assertEqual(p.donors(busy,15,candidate('AL'),True),[])
        busy.remove(('FL','baseline',3,100))
        busy.append(candidate('AL'))
        self.assertEqual(p.donors(busy,15,p.select(busy,candidate,True),True)[0][0],'AL')
        busy=[('FL','baseline',i,100) for i in range(8)]
        self.assertEqual(p.donors(busy,8,candidate('AL'),True),[busy[4]])
        self.assertIsNone(p.select(busy,lambda st:candidate(st) if st=='FL' else None,True))


class TestExtendedRamp(unittest.TestCase):
    def test_preserve_existing_allocations(self):
        busy=[]
        def candidate(st):
            if st in ('NC','TX','FL'):
                return (st,'baseline' if st=='FL' else 'counties',sum(k[0]==st for k in busy),174900)
        for i in range(20):
            key=p.select(busy,candidate,True)
            self.assertEqual(p.donors(busy,i,key,True),[])
            busy.append(key)
        self.assertEqual([sum(k[0]==st for k in busy) for st in ('FL','NC','TX')],[8,8,4])
        self.assertEqual(len(set(busy)),20)
        self.assertFalse(p.donors(busy,20,p.select(busy,candidate,True),True))
        self.assertEqual(p.donors(busy,19,None,True),[busy[-1]])

class TestMichiganBackfill(unittest.TestCase):
    def test_only_four_spare_slots(self):
        occupied=[]
        def pick(st):
            i=sum(job[0]==st for job in occupied)
            if st in ('FL','TX','MI') and i<8:
                return (st,'counties' if st=='TX' else 'baseline',i,2000)
        for i in range(20):
            job=p.select(occupied,pick,True)
            self.assertEqual(job[0]=='MI',i>=16)
            self.assertEqual(p.donors(occupied,i,job,True),[])
            occupied.append(job)
        self.assertIsNone(p.select(occupied,pick,True))
        self.assertTrue(p.allowed(('MI','counties',0,2000)))
        self.assertEqual(p.donors(occupied,16,None,True),occupied[-4:])
        occupied.pop(0)
        self.assertEqual(p.donors(occupied,19,p.select(occupied,pick,True),True)[0][0],'MI')

    def test_michigan_trial_then_verified_tiers_only(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        busy={(st,t,i,100) for st,t in [('FL','baseline'),('TX','counties')] for i in range(8)}
        with TemporaryDirectory() as tmp, patch.object(pool,'HERE',Path(tmp)), patch.object(pool,'TRIALS',Path(tmp)), patch.object(pool,'BASE',Path(tmp)), patch.object(pool,'enrolled_order',return_value=['MI']), patch.object(pool,'frozen_baseline',return_value=True), patch.object(pool,'schedule',return_value=[2000]):
            for st in ['UT','TN']:
                (Path(tmp)/st).mkdir()
                (Path(tmp)/st/'result.json').touch()
            trial=('MI','feasibility',0,3000)
            with patch.object(pool,'next_job',return_value=trial):
                self.assertEqual(pool.ncrc_job(busy,set(),set()),trial)
            (Path(tmp)/'MI').mkdir()
            (Path(tmp)/'MI/result.json').touch()
            self.assertIsNone(pool.ncrc_job(busy,set(),set()))
            folder=Path(tmp)/'mmap-bundles/MI'
            folder.mkdir(parents=True)
            (folder/'counties-verified.json').touch()
            for i in range(4):
                job=pool.ncrc_job(busy,set(),set())
                self.assertEqual(job,('MI','counties',i,2000))
                busy.add(job)
            self.assertIsNone(pool.ncrc_job(busy,set(),set()))

class TestSuccessors(unittest.TestCase):
    def test_each_terminal_releases_only_its_slots(self):
        for finished,expected in [
            ('',()),('FL',('PA',)),('TX',('WI',)),('FL TX',('PA','WI')),
            ('FL TX WI',('PA','GA')),('FL TX PA',('WI','GA')),
            ('FL TX PA WI',('GA','NY')),('FL TX PA WI NY',('GA','AZ')),
            ('FL TX PA WI GA NY AZ',()),('FL PA',('GA',))]:
            def done(st,tier):
                self.assertEqual(tier,'counties' if st=='TX' else 'baseline')
                return st in finished.split()
            self.assertEqual(p.successors(done),expected)

    def test_new_slots_preserve_michigan_and_texas(self):
        jobs=[(s,'counties',i,100) for s,n in [('TX',8),('MI',4)] for i in range(n)]
        jobs.extend(('PA','baseline',i,100) for i in range(8))
        self.assertEqual(p.donors(jobs,20,None,True,('PA',)),[])
        self.assertEqual(p.donors(jobs,20,None,True,()),jobs[-8:])

    def test_wait_for_final_decision_and_verified_bundle(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as tmp, patch.object(pool,'BASE',Path(tmp)), patch.object(pool,'HERE',Path(tmp)), patch.object(pool,'schedule',return_value=[2000]):
            audit=Path(tmp)/'FL/baseline/audits/01000000/decision.json'
            audit.parent.mkdir(parents=True)
            def decide(status):
                audit.write_text(json.dumps(dict(state='FL',tier='baseline',steps=1000000,status=status)))
            decide('awaiting confirmation')
            self.assertFalse(pool.successor_states())
            decide('did not converge')
            self.assertEqual(pool.successor_states(),('PA',))
            self.assertIsNone(pool.successor_job(set(),set(),set()))
            decide('frozen')
            verified=Path(tmp)/'mmap-bundles/PA/baseline-verified.json'
            verified.parent.mkdir(parents=True)
            verified.touch()
            busy=set()
            for i in range(8):
                job=pool.successor_job(busy,set(),set())
                self.assertEqual(job,('PA','baseline',i,2000))
                busy.add(job)
            self.assertIsNone(pool.successor_job(busy,set(),set()))
