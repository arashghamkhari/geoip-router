import contextlib
import io
import os
from pathlib import Path
import signal
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import geoip_router as router


ROOT = Path(__file__).resolve().parents[1]


class Link(dict):
    def get_attr(self, name):
        return self["name"]


class FakeIPRoute:
    def __init__(self):
        self.routes = []
        self.calls = []
        self.links = {"eth0": 2, "eth1": 3}

    def __enter__(self): return self
    def __exit__(self, *args): pass
    def link_lookup(self, ifname): return [self.links[ifname]] if ifname in self.links else []
    def get_links(self): return [Link(index=index, name=name) for name, index in self.links.items()]
    def get_routes(self, **kwargs): return list(self.routes)
    def route(self, action, **kwargs):
        self.calls.append((action, kwargs))
        network = router.ipaddress.ip_network(kwargs["dst"])
        if action == "add":
            self.routes.append({"dst_len": network.prefixlen, "table": kwargs["table"], "proto": kwargs["proto"],
                "oif": kwargs["oif"], "attrs": [("RTA_DST", str(network.network_address)),
                ("RTA_GATEWAY", kwargs.get("gateway")), ("RTA_TABLE", kwargs["table"])]})
        else:
            self.routes = [r for r in self.routes if not (r["attrs"][0][1] == str(network.network_address)
                and r["dst_len"] == network.prefixlen and r["proto"] == kwargs["proto"])]


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.ipr = FakeIPRoute()
        self.patch = patch.object(router, "IPRoute", return_value=self.ipr)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.cidr = "198.51.100.0/24"
        self.config = router.Config({"IR": router.CountryRouteConfig("eth0", "192.0.2.1")})

    def sync(self, config=None, managed=None):
        return router.sync_routes({"IR": {self.cidr}}, config or self.config, managed if managed is not None else set())

    def test_conflicting_route_is_untouched(self):
        self.ipr.route("add", dst=self.cidr, oif=3, gateway="192.0.2.2", table=254, proto=4)
        before = list(self.ipr.routes)
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            owned = self.sync()
        router.cleanup_routes(owned)
        self.assertEqual(self.ipr.routes, before)
        self.assertIn("conflict", errors.getvalue())

    def test_restart_recovers_and_cleans_owned_route(self):
        self.sync()
        self.assertEqual(self.ipr.routes[0]["proto"], router.ROUTE_PROTOCOL)
        recovered = self.sync(managed=set())
        self.assertEqual(len(recovered), 1)
        router.cleanup_routes(recovered)
        self.assertEqual(self.ipr.routes, [])

    def test_restart_removes_obsolete_route(self):
        self.sync()
        router.sync_routes({}, self.config, set())
        self.assertEqual(self.ipr.routes, [])

    def test_interface_change_replaces_owned_route(self):
        owned = self.sync()
        new = router.Config({"IR": router.CountryRouteConfig("eth1", "192.0.2.2")})
        self.sync(new, owned)
        self.assertEqual([x[0] for x in self.ipr.calls], ["add", "del", "add"])
        self.assertEqual(self.ipr.routes[0]["oif"], 3)

    def test_other_table_does_not_conflict(self):
        self.ipr.route("add", dst=self.cidr, oif=3, table=100, proto=4)
        self.assertEqual(len(self.sync()), 1)
        self.assertEqual(len(self.ipr.routes), 2)

    def test_race_conflict_is_not_owned(self):
        from pyroute2.netlink.exceptions import NetlinkError
        with patch.object(router, "add_route", side_effect=NetlinkError(17)):
            with contextlib.redirect_stderr(io.StringIO()):
                owned = self.sync()
        self.assertFalse(owned)


class StartupTests(unittest.TestCase):
    def run_startup(self, cached, md5):
        handlers = {}
        config = router.Config({"IR": router.CountryRouteConfig("eth0")})
        downloaded = {"IR": {"198.51.100.0/24"}}
        events = []

        def sync(*args):
            events.append("sync")
            return set()

        def download(path):
            events.append("download")

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(router, "ensure_dirs"))
            stack.enter_context(patch.object(router, "STATE_DIR", Path(stack.enter_context(tempfile.TemporaryDirectory()))))
            stack.enter_context(patch.object(router.signal, "signal", side_effect=lambda sig, fn: handlers.update({sig: fn})))
            stack.enter_context(patch.object(router, "load_config", return_value=config))
            stack.enter_context(patch.object(router, "load_state", return_value={"last_md5": md5}))
            stack.enter_context(patch.object(router, "load_exported_cidrs", side_effect=[cached, downloaded]))
            stack.enter_context(patch.object(router, "get_md5_from_remote", return_value="current"))
            fetch = stack.enter_context(patch.object(router, "download_zip", side_effect=download))
            stack.enter_context(patch.object(router, "extract_country_cidrs"))
            save = stack.enter_context(patch.object(router, "save_state"))
            sync_mock = stack.enter_context(patch.object(router, "sync_routes", side_effect=sync))
            stack.enter_context(patch.object(router, "cleanup_routes"))
            stack.enter_context(patch.object(router.time, "sleep", side_effect=lambda _: handlers[signal.SIGTERM](None, None)))
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                router.main()
            self.assertEqual(errors.getvalue(), "")
            return events, fetch.call_count, save.call_count, sync_mock.call_args_list

    def test_fresh_install_downloads_before_sync(self):
        events, fetch, save, calls = self.run_startup({}, None)
        self.assertEqual(events, ["download", "sync"])
        self.assertEqual((fetch, save), (1, 1))
        self.assertEqual(calls[0].args[0], {"IR": {"198.51.100.0/24"}})

    def test_missing_cache_downloads_even_with_current_md5(self):
        events, fetch, _, _ = self.run_startup({}, "current")
        self.assertEqual(events, ["download", "sync"])
        self.assertEqual(fetch, 1)

    def test_current_cache_syncs_without_download(self):
        events, fetch, save, _ = self.run_startup({"IR": {"198.51.100.0/24"}}, "current")
        self.assertEqual(events, ["sync"])
        self.assertEqual((fetch, save), (0, 0))

    def test_outdated_cache_syncs_then_applies_downloaded_data(self):
        cached = {"IR": {"203.0.113.0/24"}}
        events, fetch, save, calls = self.run_startup(cached, "old")
        self.assertEqual(events, ["sync", "download", "sync"])
        self.assertEqual((fetch, save), (1, 1))
        self.assertEqual(calls[0].args[0], cached)
        self.assertEqual(calls[1].args[0], {"IR": {"198.51.100.0/24"}})


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / "app"
        self.app.mkdir()
        (self.app / "marker").write_text("old")
        self.unit = self.root / "service"
        self.unit.write_text("old unit")
        self.library = self.root / "installer.sh"
        self.library.write_text((ROOT / "install.sh").read_text().rsplit('main "$@"', 1)[0])

    def run_transaction(self, fail):
        script = """source "$1"
APP_DIR="$TEST_ROOT/app"
SERVICE_FILE="$TEST_ROOT/service"
install_app_files() { echo new > "$1/marker"; }
install_python_deps() { [[ "$FAIL" != deps ]]; }
install_config() { :; }
systemctl() { echo "$*" >> "$TEST_ROOT/calls"; if [[ "$1" == is-active && "$FAIL" == health && -f "$TEST_ROOT/starting" ]]; then return 1; fi; return 0; }
install_service() { echo new > "$SERVICE_FILE"; touch "$TEST_ROOT/starting"; [[ "$FAIL" != start ]]; }
install_transaction
"""
        return subprocess.run(["bash", "-c", script, "test", str(self.library)],
            env=dict(os.environ, TEST_ROOT=str(self.root), FAIL=fail), capture_output=True, text=True)

    def test_dependency_failure_preserves_previous_installation(self):
        result = self.run_transaction("deps")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.app / "marker").read_text(), "old")
        self.assertEqual(self.unit.read_text(), "old unit")

    def test_service_failure_rolls_back(self):
        for failure in ("start", "health"):
            with self.subTest(failure=failure):
                result = self.run_transaction(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((self.app / "marker").read_text(), "old")
                self.assertEqual(self.unit.read_text(), "old unit")
                self.assertIn("start geoip-router.service", (self.root / "calls").read_text())
                (self.root / "starting").unlink(missing_ok=True)

    def test_success_installs_new_release(self):
        result = self.run_transaction("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.app / "marker").read_text().strip(), "new")
        self.assertEqual(self.unit.read_text().strip(), "new")


if __name__ == "__main__":
    unittest.main()
