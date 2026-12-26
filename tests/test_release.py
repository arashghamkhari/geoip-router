import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'dist').mkdir()
        self.files = []
        for arch in ('amd64', 'arm64'):
            name = f'geoip-router-2.3.4-{arch}.deb'
            content = arch.encode()
            (self.root / 'dist' / name).write_bytes(content)
            (self.root / 'dist' / (name + '.sha256')).write_text(hashlib.sha256(content).hexdigest() + '  ' + name + '\n')
            self.files.extend(['dist/' + name, 'dist/' + name + '.sha256'])
        gh = self.root / 'gh'
        gh.write_text('''#!/usr/bin/python3
import json, os, sys
with open(os.environ['CALLS'], 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
if sys.argv[1] == 'api':
    if os.environ.get('TAG_COMMIT'):
        print(os.environ['TAG_COMMIT'])
    else:
        sys.exit(1)
elif sys.argv[1:3] == ['release', 'view']:
    sys.exit(0 if os.environ.get('EXISTING_RELEASE') else 1)
''')
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.root) + ':' + os.environ['PATH'],
                        VERSION='2.3.4', GITHUB_SHA='abc123', GH_REPO='arashghamkhari/geoip-router',
                        CALLS=str(self.root / 'calls'))

    def run_release(self, **env):
        result = subprocess.run(['bash', str(ROOT / 'scripts/publish-release.sh')], cwd=self.root,
                                env=dict(self.env, **env), capture_output=True, text=True)
        calls = self.root / 'calls'
        self.calls = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
        return result

    def test_new_release_includes_packages_checksums_and_source_commit(self):
        result = self.run_release()
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(c for c in self.calls if c[:2] == ['release', 'create'])
        self.assertEqual(create[2], 'v2.3.4')
        self.assertEqual(create[create.index('--target') + 1], 'abc123')
        self.assertTrue(all(name in create for name in self.files))

    def test_existing_release_receives_all_assets(self):
        result = self.run_release(EXISTING_RELEASE='1', TAG_COMMIT='abc123')
        self.assertEqual(result.returncode, 0, result.stderr)
        upload = next(c for c in self.calls if c[:2] == ['release', 'upload'])
        self.assertTrue(all(name in upload for name in self.files))
        self.assertFalse(any(c[:2] == ['release', 'create'] for c in self.calls))

    def test_wrong_tag_commit_is_rejected(self):
        self.assertNotEqual(self.run_release(TAG_COMMIT='another-commit').returncode, 0)
        self.assertFalse(any(c[0] == 'release' for c in self.calls))

    def test_missing_architecture_blocks_release(self):
        (self.root / 'dist/geoip-router-2.3.4-arm64.deb').unlink()
        self.assertNotEqual(self.run_release().returncode, 0)
        self.assertFalse(self.calls)

    def test_bad_checksum_blocks_release(self):
        (self.root / 'dist/geoip-router-2.3.4-arm64.deb').write_bytes(b'corrupt')
        self.assertNotEqual(self.run_release().returncode, 0)
        self.assertFalse(self.calls)
