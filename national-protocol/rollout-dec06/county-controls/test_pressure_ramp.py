import unittest
from pressure_ramp import PressureWarning, MemoryRecovery

class RecoveryTests(unittest.TestCase):
    def test_safe_interval(self):
        r=MemoryRecovery()
        for t in range(0,120,2):
            self.assertFalse(r.ready(t,120,'memory warning',True))
        self.assertTrue(r.ready(120,120,'memory warning',True))

    def test_interruptions_restart_window(self):
        for reason,eligible in [('memory warning',False),('falling battery',True),(None,True)]:
            r=MemoryRecovery()
            for t in range(0,120,2):
                r.ready(t,120,'memory warning',True)
            self.assertFalse(r.ready(120,120,reason,eligible))
            self.assertFalse(r.ready(122,120,'memory warning',True))
            self.assertFalse(r.ready(260,120,'memory warning',True))

class WarningTests(unittest.TestCase):
    def test_one_shed_per_warning(self):
        p=PressureWarning()
        self.assertEqual(p.observe(2,0,5,4,0,0,5),(4,True))
        self.assertEqual(p.observe(2,10,4,4,0,0,4),(4,False))
        self.assertEqual(p.observe(2,60,4,4,0,0,4),(4,False))
        p.observe(1,70,4,4,0,0,4)
        self.assertEqual(p.observe(2,90,4,4,0,0,4),(3,True))
    def test_shared_slot_shed_counts(self):
        p=PressureWarning()
        self.assertEqual(p.observe(2,0,5,4,1,1,4),(4,False))
        self.assertEqual(p.observe(2,20,4,4,0,1,4),(4,False))
        self.assertEqual(p.observe(2,50,4,4,0,0,4),(4,False))
    def test_shared_slot_unresponsive(self):
        p=PressureWarning()
        p.observe(2,0,5,4,1,1,4)
        self.assertEqual(p.observe(2,26,4,4,1,1,4),(4,True))
        self.assertEqual(p.observe(2,60,4,4,1,1,3),(4,False))
    def test_idle_warning_preserves_budget_without_exceeding_stable(self):
        from parallel_pilot import idle_warning_budget
        self.assertEqual(idle_warning_budget(14,15,0),14)
        self.assertEqual(idle_warning_budget(14,15,12),12)
        self.assertEqual(idle_warning_budget(14,8,0),8)
        self.assertEqual(idle_warning_budget(0,15,0),1)

    def test_interrupted_ramp_keeps_last_warning_cap(self):
        from parallel_pilot import interrupted_budget
        self.assertEqual(interrupted_budget(15,12,0),12)
        self.assertEqual(interrupted_budget(15,2,12),12)
        self.assertEqual(interrupted_budget(8,2,12),8)
        self.assertEqual(interrupted_budget(15,2,0),2)
