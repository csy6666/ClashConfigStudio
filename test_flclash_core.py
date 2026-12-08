import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from app import generate


CORE = os.environ.get('CLASHSTUDIO_FLCLASH_CORE')


@unittest.skipUnless(os.name == 'nt' and CORE and Path(CORE).is_file() and shutil.which('node'), 'set CLASHSTUDIO_FLCLASH_CORE and install Node.js on Windows')
class FlClashCoreTests(unittest.TestCase):
    def test_generated_config_is_readable_and_invalid_yaml_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            valid = root / 'generated.yaml'
            invalid = root / 'invalid.yaml'
            valid.write_bytes(generate({'mode':'template', 'preset':'global'}))
            invalid.write_text('proxies: [', encoding='utf-8')
            command = ['node', str(Path(__file__).with_name('verify_flclash_core.js')), CORE]
            accepted = subprocess.run(command + [str(valid)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
            rejected = subprocess.run(command + [str(invalid)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            self.assertIn('PASS generated.yaml', accepted.stdout)
            self.assertNotEqual(rejected.returncode, 0)


if __name__ == '__main__':
    unittest.main()
