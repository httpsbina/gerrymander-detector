import unittest

from redraw_priority import REDRAW, enrolled_order
from tx_pilot import power_mode


class BatteryDispatchTest(unittest.TestCase):
    def test_dispatch_order(self):
        self.assertEqual(enrolled_order()[:9],list(REDRAW))

    def test_distinguishes_power_sources(self):
        for name, mode in [('70W USB-C Power Adapter', 'adapter'), ('Dock', 'hold')]:
            source = power_mode(dict(ExternalConnected=True, AdapterDetails=dict(Name=name)))
            self.assertEqual(source, mode)

        self.assertEqual(power_mode(dict(ExternalConnected=False)), 'battery')
        self.assertEqual(power_mode({}), 'hold')
