"""Fen Light Patched skips to the next source when a4k says the only Dutch subtitle cannot fit.

a4kSubtitles Patched sets `subs.skip_source` when the only Dutch subtitle fits neither with a shift, per
section nor through an AI-translated English one, and every embedded subtitle track is Russian
(Miss Scarlet S04E03, 2026-12-19). Fen's player then goes on to the next source at the same point, at
most twice per play and only when another source is left. tests/fenlight_subtitle_skip_checks.py runs
the checks; they replace Kodi modules, so in a child process.
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / 'plugin.video.fenlight.patched/resources/lib'


class SubtitleSourceSkipTests(unittest.TestCase):
	def test_subtitle_source_skip(self):
		run = subprocess.run([sys.executable, str(HERE / 'fenlight_subtitle_skip_checks.py'), str(LIB)], capture_output=True, text=True, timeout=120)
		self.assertIn('ALL OK', run.stdout, run.stdout + run.stderr)


if __name__ == '__main__':
	unittest.main()
