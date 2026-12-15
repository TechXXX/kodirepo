"""Usenet in Fen Light Patched 2.0.180: Easynews only, as the last resort, without Kodi.

NZBGeek and direct NNTP streaming are built but unreleased (usenet.RELEASED is False): hidden, off whatever
was saved, and the stream server does not start. Usenet is searched once when a scrape finds nothing, or when
none of the sources found will play, and only Easynews kept for Usenet ("Only For Scrape Usenet And Usenet
Retry"): never after a cancel, never twice, and after a prescrape only once the full scrape failed too.
tests/fenlight_usenet_retry_checks.py runs the checks; they replace Kodi modules, so in a child process.
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / 'plugin.video.fenlight.patched/resources/lib'


class UsenetRetryTests(unittest.TestCase):
	def test_usenet_retry(self):
		run = subprocess.run([sys.executable, str(HERE / 'fenlight_usenet_retry_checks.py'), str(LIB)], capture_output=True, text=True, timeout=120)
		self.assertIn('ALL OK', run.stdout, run.stdout + run.stderr)


if __name__ == '__main__':
	unittest.main()
