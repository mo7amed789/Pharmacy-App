import unittest
from unittest.mock import patch
import firewall

HOTSPOT = '192.168.137.0/24'


class FirewallScopeTests(unittest.TestCase):
    def test_a_public_rule_is_scoped_to_the_hotspot_not_the_local_subnet(self):
        # v6.82: القاعدة العامة (اللي الهوت سبوت شغال عليها) كانت بتتفتح على
        # localsubnet — يعني أي شبكة كافيه أو شبكة بيت توصل لصفحة الدخول
        # ولـ /api/delivery/pickup. الصح إنها تتحدد بشبكة الهوت سبوت نفسها.
        with patch('firewall.hotspot_subnets', return_value=[HOTSPOT]), \
                patch('firewall._run_netsh', return_value=(True, 'OK', '')) as run:
            self.assertTrue(firewall._add_single_rule('synthetic', 8080, 'public')[0])
            self.assertIn('remoteip=%s' % HOTSPOT, run.call_args.args[0])
            self.assertNotIn('remoteip=localsubnet', run.call_args.args[0])

    def test_a_private_rule_stays_on_the_local_subnet(self):
        with patch('firewall.hotspot_subnets', return_value=[HOTSPOT]), \
                patch('firewall._run_netsh', return_value=(True, 'OK', '')) as run:
            self.assertTrue(firewall._add_single_rule('synthetic', 8080, 'private')[0])
            self.assertIn('remoteip=localsubnet', run.call_args.args[0])

    def test_all_known_existing_names_are_narrowed(self):
        with patch('firewall.is_windows', return_value=True), \
                patch('firewall.hotspot_subnets', return_value=[HOTSPOT]), \
                patch('firewall._rule_info', return_value=(True, {'public'})), \
                patch('firewall._run_netsh', return_value=(True, 'OK', '')) as run:
            self.assertTrue(firewall.restrict_existing_rules()[0])
            self.assertEqual(5, run.call_count)
            ips = [' '.join(c.args[0]) for c in run.call_args_list]
            for cmd in ips:
                self.assertIn('remoteip=', cmd)
            # private rules keep localsubnet, public rules use the hotspot subnet
            self.assertTrue(any('remoteip=localsubnet' in c for c in ips))
            self.assertTrue(any('remoteip=%s' % HOTSPOT in c for c in ips))

    def test_failed_scope_update_does_not_report_success(self):
        with patch('firewall.is_windows', return_value=True), \
                patch('firewall._rule_info', return_value=(True, {'public'})), \
                patch('firewall._run_netsh', return_value=(False, '', 'denied')):
            self.assertFalse(firewall.add_rule()[0])


if __name__ == '__main__':
    unittest.main()
