"""Renders every UI view against a live server inside a minimal fake DOM.

This is the only automated check that the browser code actually runs: a typo in a
view function would otherwise only show up when a human opens the page. It also
watches what a same-page click does to the DOM: filtering the ledger or changing a
sitting has to update that region, not blank the page and paint a skeleton over it.
Skipped when Node.js is not installed (the app itself has no Node dependency).
"""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@unittest.skipIf(NODE is None, 'Node.js is not installed; UI render check skipped')
class ViewSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, DATABASE_PATH=str(Path(self.tmp.name) / 'ui.db'))
        init = subprocess.run([sys.executable, 'app.py', '--init'], cwd=ROOT, env=self.env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertEqual(init.returncode, 0, 'could not initialize the demo database')
        self.port = free_port()
        self.server = subprocess.Popen([sys.executable, 'app.py', '--port', str(self.port)], cwd=ROOT, env=self.env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f'http://127.0.0.1:{self.port}'
        for _ in range(120):
            try:
                urllib.request.urlopen(base + '/api/me', timeout=1)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.1)
        else:
            self.fail('server did not start')

    def tearDown(self):
        self.server.terminate()
        try:
            self.server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.server.kill()
        self.tmp.cleanup()

    def test_every_view_renders(self):
        result = subprocess.run([NODE, 'tests/js/view-smoke.cjs'], cwd=ROOT,
                                env=dict(self.env, BASE=f'http://127.0.0.1:{self.port}'),
                                capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('all views rendered', result.stdout)


if __name__ == '__main__':
    unittest.main()
