"""Fen Light Patched Binge Mode: skip every TheIntroDB intro and recap without a button.

Turned on in Settings > TheIntroDB or from the show, season and episode context menu (2.0.194).
tests/fenlight_binge_mode_checks.py runs the checks; they replace Kodi modules, so in a child process.
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / 'plugin.video.fenlight.patched/resources/lib'


class BingeModeTests(unittest.TestCase):
	def test_binge_mode(self):
		run = subprocess.run([sys.executable, str(HERE / 'fenlight_binge_mode_checks.py'), str(LIB)], capture_output=True, text=True, timeout=120)
		self.assertIn('ALL OK', run.stdout, run.stdout + run.stderr)


if __name__ == '__main__':
	unittest.main()
