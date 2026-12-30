import unittest
from adapter_grace import AdapterGrace


class TestAdapterGrace(unittest.TestCase):
    def test_deadline_and_reconnection(self):
        guard = AdapterGrace()
        self.assertFalse(guard.should_stop(False, 80, 100))
        self.assertFalse(guard.should_stop(False, 80, 279.9))
        self.assertTrue(guard.should_stop(False, 80, 280))
        self.assertFalse(guard.should_stop(True, 79, 281))
        self.assertFalse(guard.should_stop(False, 81, 290))
        self.assertTrue(guard.should_stop(False, 79, 291))

    def test_short_outages_do_not_accumulate(self):
        guard = AdapterGrace()
        for start in (10, 200, 400):
            self.assertFalse(guard.should_stop(False, 95, start))
            self.assertFalse(guard.should_stop(False, 95, start+179))
            self.assertFalse(guard.should_stop(True, 95, start+180))
