"""Run as root inside a fresh network namespace, never on the host network."""
import contextlib
import io
import os
from pathlib import Path
import sys
import unittest

app = Path(os.environ.get('GEOIP_ROUTER_TEST_APP', Path(__file__).resolve().parents[1]))
sys.path[:0] = [str(app), str(app / 'vendor')]
import geoip_router as router
from pyroute2 import IPRoute


class KernelRoutes(unittest.TestCase):
    def setUp(self):
        self.ipr = IPRoute()
        self.addCleanup(self.ipr.close)
        # Fail closed if someone invokes this outside an empty test namespace.
        links = self.ipr.get_links()
        self.assertEqual([link.get_attr('IFLA_IFNAME') for link in links], ['lo'])
        self.ipr.link('set', index=1, state='up')
        self.cidr = '198.51.100.0/24'
        self.config = router.Config({'IR': router.CountryRouteConfig('lo')})

    def tearDown(self):
        for proto in (router.ROUTE_PROTOCOL, 4):
            for table in (254, 100):
                try:
                    self.ipr.route('del', dst=self.cidr, table=table, proto=proto)
                except Exception:
                    pass

    def test_create_recover_remove(self):
        router.sync_routes({'IR': {self.cidr}}, self.config, set())
        owned, _ = router.get_existing_routes_snapshot(self.ipr)
        self.assertEqual(len(owned), 1)
        # Simulate memory loss after a process crash.
        router.sync_routes({}, self.config, set())
        self.assertFalse(router.get_existing_routes_snapshot(self.ipr)[0])

    def test_foreign_route_survives(self):
        self.ipr.route('add', dst=self.cidr, oif=1, proto=4, table=254)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(router.sync_routes({'IR': {self.cidr}}, self.config, set()))
        router.cleanup_routes(set(), strict=True)
        self.assertIn(self.cidr, router.get_existing_routes_snapshot(self.ipr)[1])

    def test_other_table_does_not_block(self):
        self.ipr.route('add', dst=self.cidr, oif=1, proto=4, table=100)
        self.assertEqual(len(router.sync_routes({'IR': {self.cidr}}, self.config, set())), 1)
        router.cleanup_routes(set(), strict=True)
        self.assertFalse(router.get_existing_routes_snapshot(self.ipr)[0])
        self.assertTrue(any(r.get_attr('RTA_DST') == '198.51.100.0'
                            for r in self.ipr.get_routes(table=100)))


if __name__ == '__main__':
    unittest.main()
