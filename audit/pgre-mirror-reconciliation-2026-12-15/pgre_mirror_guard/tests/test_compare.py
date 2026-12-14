from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMirrorCompare(TransactionCase):
    def test_compare_classifies_missing_drift_and_match(self):
        G = self.env['pgre.mirror.guard']
        src = {
            1: {'state': 'paid', 'amount': 100.0, 'date': '2026-12-08'},      # same
            2: {'state': 'paid', 'amount': 100.0, 'date': '2026-12-08'},      # missing (00174 case)
            3: {'state': 'posted', 'amount': 1000000.0, 'date': '2026-12-04'},  # amount drift (CR/2026/12/0002)
            4: {'state': 'cancel', 'amount': 41000.0, 'date': '2025-05-19'},  # cancelled on PGRE, posted here
            5: {'state': 'draft', 'amount': 5.0, 'date': '2026-01-01'},       # draft on PGRE, absent here: fine
        }
        mapping = {1: 11, 3: 13, 4: 14}
        local = {11: (11, '2026-12-08', 100.0, 'paid'), 13: (13, '2026-12-04', 890000.0, 'posted'),
                 14: (14, '2025-05-19', 41000.0, 'posted')}
        match, missing, drift = G._compare(src, mapping, local, 'amount')
        self.assertEqual(match, 2)
        self.assertEqual(missing, [2])
        self.assertEqual(sorted(drift), [3, 4])
        self.assertIn('amount', drift[3])
        self.assertIn('state', drift[4])
