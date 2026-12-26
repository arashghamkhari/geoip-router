import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build_deb', ROOT / 'scripts/build-deb.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class PackagingTests(unittest.TestCase):
    def test_invalid_version_rejected_before_build(self):
        with self.assertRaises(ValueError):
            builder.build('1.0;bad', 'amd64', '/tmp/unused-output')

    def test_package_metadata_and_hooks_for_both_architectures(self):
        def fake_pip(command, **kwargs):
            if 'pip' in command:
                self.assertIn('--require-hashes', command)
                self.assertIn('--only-binary=:all:', command)
                Path(command[command.index('--target') + 1]).mkdir()
                return
            return subprocess.run(command, **kwargs)

        original_run = subprocess.run
        # Keep dpkg-deb real, mock only dependency downloads.
        def run(command, **kwargs):
            if 'pip' in command:
                return fake_pip(command, **kwargs)
            return original_run(command, **kwargs)

        with tempfile.TemporaryDirectory() as temp:
            for arch in ('amd64', 'arm64'):
                with patch.object(builder.subprocess, 'run', side_effect=run):
                    builder.build('1.0.4', arch, temp)
                package = Path(temp) / f'geoip-router-1.0.4-{arch}.deb'
                fields = original_run(['dpkg-deb', '-f', str(package)], check=True, capture_output=True, text=True).stdout
                self.assertIn('Architecture: ' + arch, fields)
                self.assertIn('python3 (>= 3.12)', fields)
                control = Path(temp) / arch
                original_run(['dpkg-deb', '-e', str(package), str(control)], check=True)
                self.assertEqual((control / 'conffiles').read_text(), '/etc/geoip-router\n')
                for name in ('preinst', 'postinst', 'prerm', 'postrm'):
                    original_run(['sh', '-n', str(control / name)], check=True)
                    self.assertTrue((control / name).stat().st_mode & 0o111)


if __name__ == '__main__':
    unittest.main()
